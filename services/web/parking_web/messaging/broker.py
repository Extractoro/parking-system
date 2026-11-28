"""Thin helpers over Kafka (aiokafka) for the publisher, the handler and the gateways.

They only connect, send and read. What is sent, when a message counts as processed, which
consumer group a process uses (one per handler, one per gateway or one shared) are the
decisions of labs 4 and 5. With RabbitMQ instead of Kafka write the same two helpers for it.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.structs import ConsumerRecord

from .. import config


async def start_producer() -> AIOKafkaProducer:
    """acks="all": send() returns after the broker stored the message (O4.2 relies on this)."""
    producer = AIOKafkaProducer(bootstrap_servers=config.KAFKA_BOOTSTRAP, acks="all", enable_idempotence=True)
    await producer.start()
    return producer


async def send(
    producer: AIOKafkaProducer, topic: str, key: str, value: dict, headers: dict[str, str] | None = None
) -> None:
    await producer.send_and_wait(
        topic,
        key=key.encode(),
        value=json.dumps(value, ensure_ascii=False).encode(),
        headers=[(name, data.encode()) for name, data in (headers or {}).items()],
    )


async def consume(topic: str, group_id: str, handle: Callable[[ConsumerRecord], Awaitable[None]],
                  stop: asyncio.Event | None = None) -> None:
    """Read `topic` in `group_id`; the offset is committed only after `handle` returned.

    If `handle` raises, the offset is not committed and the process stops: after a restart the
    message comes again. Retries with a pause and the quarantine (D4.4) are yours to add.

    With `stop` (lab 6, O6.3): one record at a time; once `stop` is set the record in hand is finished,
    its offset committed, and the function returns - no new record is taken. Waiting for a record is
    bounded (0.5 s), so an idle consumer notices `stop` at once.
    """
    if stop is not None:
        return await _consume_until(topic, group_id, handle, stop)
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=config.KAFKA_BOOTSTRAP,
        group_id=group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )
    await consumer.start()
    try:
        async for record in consumer:
            await handle(record)
            await consumer.commit()
    finally:
        await consumer.stop()


async def _consume_until(topic: str, group_id: str, handle: Callable[[ConsumerRecord], Awaitable[None]],
                         stop: asyncio.Event) -> None:
    consumer = AIOKafkaConsumer(
        topic,
        bootstrap_servers=config.KAFKA_BOOTSTRAP,
        group_id=group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )
    await consumer.start()
    try:
        while not stop.is_set():
            batch = await consumer.getmany(timeout_ms=500, max_records=1)
            for tp, records in batch.items():
                for record in records:
                    await handle(record)  # finished even if stop was set meanwhile
                    await consumer.commit({tp: record.offset + 1})
    finally:
        await consumer.stop()
