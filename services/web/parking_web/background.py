"""Common start of the background processes (publisher, worker, router): log, wait, stop on SIGTERM."""

import asyncio
import signal
from collections.abc import Awaitable, Callable

from parking_common.jsonlog import log


def run(main: Callable[[asyncio.Event], Awaitable[None]]) -> None:
    async def wrapper() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        def on_signal(sig: signal.Signals) -> None:
            # lab 6 (O6.3): no new work is taken; the batch / message in hand is finished and committed
            log("process.draining", signal=sig.name)
            stop.set()

        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, on_signal, sig)

        log("process.started")
        await main(stop)
        log("process.stopped")

    asyncio.run(wrapper())
