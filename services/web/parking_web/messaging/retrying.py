"""Retries of the background processes (worker -> simulator, relay -> DPC) and their stop.

A pause grows 1, 2, 4, 8 s and stays at RETRY_CAP_S; a Retry-After of the answer is a lower bound.
There is no attempt limit (no quarantine, D4.4 is not chosen): the message waits at its offset until the
other side is back. SIGTERM ends the wait with Stopping, the offset is not committed, and after the
restart the same message is read again.
"""

import asyncio
import json

from aiokafka.structs import ConsumerRecord

from parking_common.jsonlog import log

from .. import config
from . import broker


class Stopping(Exception):
    """SIGTERM during a retry: leave the message uncommitted."""


def pause_s(attempt: int, retry_after: str | None = None) -> float:
    pause = min(config.RETRY_BASE_S * 2 ** (attempt - 1), config.RETRY_CAP_S)
    try:
        return max(pause, float(retry_after)) if retry_after else pause
    except ValueError:  # an HTTP date instead of seconds: keep the computed pause
        return pause


async def sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        return
    raise Stopping


def decode(record: ConsumerRecord) -> dict | None:
    try:
        return json.loads(record.value)
    except (TypeError, ValueError):
        log("message.undecodable", topic=record.topic, partition=record.partition, offset=record.offset)
        return None


async def consume_until_stopped(topic: str, group: str, handle, stop: asyncio.Event) -> None:
    """broker.consume until SIGTERM (lab 6, O6.3): the message in hand is finished - its result committed
    to the database by `handle`, then its offset - and only then the process exits. A message whose handler
    is still waiting to retry (the simulator or DPC is down) ends with Stopping: nothing of it is committed,
    the offset stays, and after the restart it is read again. A crash of the handler is raised: the process
    exits, Docker restarts it."""
    started = asyncio.get_running_loop().time()

    async def report_stop() -> None:
        await stop.wait()
        log("consumer.draining", topic=topic, group=group)

    reporter = asyncio.create_task(report_stop())
    try:
        await broker.consume(topic, group, handle, stop)
    except Stopping:
        log("consumer.stopped", topic=topic, group=group, reason="retry wait interrupted, offset not committed")
        raise
    finally:
        reporter.cancel()
    log("consumer.stopped", topic=topic, group=group, seconds=round(asyncio.get_running_loop().time() - started, 1))
