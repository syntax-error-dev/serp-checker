import argparse
import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from . import storage
from .config import DEMO, Settings
from .providers import provider
from .runner import process


def bounded(low: int, high: int):
    def convert(value: str) -> int:
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"Expected {low}..{high}")
        return number

    return convert


def arguments(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="serp-checker")
    p.add_argument("--db", default="serp.db")
    p.add_argument("--run-id", default=date.today().strftime("%G-W%V"))
    commands = p.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--demo", action="store_true")
    for name in ("keywords", "geos"):
        init.add_argument("--" + name, type=Path)
    run = commands.add_parser("run")
    for name, default, low, high in [
        ("limit", 0, 0, 10**9),
        ("top", 10, 1, 100),
        ("pages", 2, 1, 10),
        ("timeout", 45, 1, 300),
        ("max-retries", 2, 0, 5),
        ("concurrency", 1, 1, 8),
        ("delay", 5, 1, 300),
    ]:
        run.add_argument(
            "--" + name,
            type=bounded(low, high),
            default=default,
            metavar=f"{low}..{high}",
        )
    for flag in ("headed", "retry-errors", "live"):
        run.add_argument("--" + flag, action="store_true")
    commands.add_parser("status")
    commands.add_parser("export").add_argument(
        "--out", type=Path, default=Path("results.csv")
    )
    a = p.parse_args(argv)
    if a.command == "init":
        if a.demo and not (a.keywords or a.geos):
            a.keywords, a.geos = DEMO / "keywords.csv", DEMO / "geos.csv"
        elif a.demo or not (a.keywords and a.geos):
            p.error("Choose --demo or both --keywords and --geos")
    return a


async def execute(db: sqlite3.Connection, a: argparse.Namespace) -> int:
    name = storage.source(db, a.run_id)
    if a.live != (name == "google"):
        raise ValueError("Check --live and run ID")
    if a.live and a.concurrency != 1:
        raise ValueError("Live checks require concurrency 1")
    rows = storage.jobs(db, a.run_id, a.retry_errors, a.limit)
    if not rows:
        return 0
    cfg = Settings(
        a.top,
        a.pages,
        a.timeout,
        a.max_retries,
        a.concurrency,
        a.delay if a.live else 0,
        a.headed,
    )
    async with provider(name, cfg) as client:
        return await process(db, rows, client, cfg)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    a = arguments(argv)
    try:
        if a.command != "init" and not Path(a.db).is_file():
            raise ValueError("Initialize database first")
        with closing(sqlite3.connect(a.db)) as db:
            storage.setup(db)
            if a.command == "init":
                storage.initialize(
                    db, a.run_id, a.keywords, a.geos, "mock" if a.demo else "google"
                )
            counts = dict(
                db.execute(
                    "SELECT status,count(*) FROM tasks WHERE run_id=? GROUP BY status",
                    (a.run_id,),
                )
            )
            if not counts:
                raise ValueError("Unknown run ID")
            if a.command == "run":
                return asyncio.run(execute(db, a))
            if a.command == "export":
                storage.export(db, a.run_id, a.out)
            else:
                print(json.dumps(dict(run_id=a.run_id, counts=counts)))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        logging.error(
            json.dumps(
                dict(
                    event="failure",
                    error=type(exc).__name__,
                    detail=str(exc)
                    if isinstance(exc, ValueError)
                    else "Check inputs, optional dependencies and output path",
                )
            )
        )
        return 1
