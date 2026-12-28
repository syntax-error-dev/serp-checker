import asyncio
import json
import logging
import sqlite3

from .config import Settings
from .providers import Provider, Restricted
from .storage import save


async def process(
    db: sqlite3.Connection, rows: list[sqlite3.Row], client: Provider, cfg: Settings
) -> int:
    queue = iter(rows)
    failed = False
    stopped = False

    async def worker() -> None:
        nonlocal failed, stopped
        first = True
        while not stopped:
            row = next(queue, None)
            if row is None:
                return
            if not first:
                await asyncio.sleep(cfg.delay)
            first = False
            key = (row["run_id"], row["keyword"], row["geo"])
            error = None
            urls = []
            for attempt in range(1, cfg.retries + 2):
                try:
                    async with asyncio.timeout(cfg.timeout):
                        urls = (await client.search(row))[: cfg.top]
                        if not urls:
                            raise ValueError("No links")
                    break
                except Exception as exc:
                    if isinstance(exc, Restricted):
                        stopped = True
                    if (
                        isinstance(exc, (TimeoutError, ConnectionError))
                        and attempt <= cfg.retries
                    ):
                        await asyncio.sleep(max(cfg.delay, 2 ** (attempt - 1)))
                        continue
                    error = type(exc).__name__
                    failed = True
                    break
            save(db, key, urls, attempt, error)
            logging.info(
                json.dumps(
                    dict(event="task", geo=key[2], attempts=attempt, error=error)
                )
            )
            await asyncio.sleep(0)

    async with asyncio.TaskGroup() as group:
        for _ in range(cfg.concurrency):
            group.create_task(worker())
    return int(failed)
