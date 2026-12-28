import asyncio
import sqlite3
from contextlib import closing

import pytest
from openpyxl import Workbook

from serpcheck import storage
from serpcheck.cli import main
from serpcheck.config import DEMO, Settings
from serpcheck.data import domain, parse, position, read_table
from serpcheck.providers import Mock, check_access
from serpcheck.runner import process


@pytest.mark.parametrize(
    "raw,expected",
    [
        (" HTTPS://WWW.Bücher.Example.:443/x", "xn--bcher-kva.example"),
        ("www2.a.example", "www2.a.example"),
        ("www.A.example/", "a.example"),
    ],
)
def test_domain(raw, expected):
    assert domain(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "localhost",
        "a..example",
        "bad name.example",
        "ftp://a.example",
        "user@a.example",
        "-a.example",
        "a.example:bad",
    ],
)
def test_invalid(raw):
    with pytest.raises(ValueError):
        domain(raw)


def test_links():
    urls = parse(
        '<a href="https://badorbit.example"><h3>False</h3></a><a href="/url?q=https%3A%2F%2Fa.orbit.example"><h3>Yes</h3></a>'
        * 2
    )
    assert len(urls) == 2
    assert position(urls, "orbit.example") == (2, "https://a.orbit.example")
    with pytest.raises(ValueError):
        parse("<h3>Empty</h3>")


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:")) as db:
        storage.setup(db)
        storage.initialize(db, "r", DEMO / "keywords.csv", DEMO / "geos.csv", "mock")
        yield db


def test_rollback(db, tmp_path):
    path = tmp_path / "words.csv"
    path.write_text("keyword;geo;domain\nx;us;a.example\ny;xx;a.example")
    with pytest.raises(ValueError):
        storage.initialize(db, "new", path, DEMO / "geos.csv", "google")
    assert not storage.jobs(db, "new", False, 0)
    db.execute(
        "CREATE TRIGGER fail BEFORE UPDATE ON tasks BEGIN SELECT raise(ABORT,'stop'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        storage.save(db, ("r", "lunar pencils", "us"), [], 1, None)
    assert not db.execute("SELECT * FROM results").fetchall()


def test_excel(tmp_path):
    file = tmp_path / "table.xlsx"
    wb = Workbook()
    wb.active.append([" GEO ", "Keyword"])
    wb.active.append(["us", 123])
    wb.save(file)
    wb.close()
    assert read_table(file) == [{"geo": "us", "keyword": "123"}]


def test_resume_export(tmp_path):
    args = ["--db", str(tmp_path / "test.db"), "--run-id", "demo"]
    out = tmp_path / "table.csv"
    for cmd in ["init --demo", "run --limit 1", "init --demo", "status"]:
        assert main(args + cmd.split()) == 0
    with closing(sqlite3.connect(args[1])) as conn:
        assert sorted(conn.execute("SELECT status FROM tasks")) == [
            ("done",),
            ("pending",),
        ]
        assert main(args + ["run", "--concurrency", "2"]) == 0
        assert list(conn.execute("SELECT attempts FROM tasks")) == [(1,), (1,)]
    assert main(args + ["export", "--out", str(out)]) == 0
    rows = read_table(out)
    assert [r["position"] for r in rows] == ["2", "", "2"]
    assert main(args + ["export", "--out", str(out)]) == 1


def test_interrupt(db):
    async def scenario():
        rows = storage.jobs(db, "r", False, 0)
        job = asyncio.create_task(process(db, rows, Mock(), Settings(delay=30)))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        remaining = storage.jobs(db, "r", False, 0)
        assert len(remaining) == 1
        assert await process(db, remaining, Mock(), Settings()) == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("status,html", [(429, ""), (403, ""), (200, "CAPTCHA")])
def test_stop(db, status, html):
    class Block:
        async def search(self, task):
            check_access(status, "", html)

    assert (
        asyncio.run(process(db, storage.jobs(db, "r", False, 0), Block(), Settings()))
        == 1
    )
    assert len(storage.jobs(db, "r", False, 0)) == 1
    assert storage.jobs(db, "r", True, 0)[0]["attempts"] == 1


def test_retries(db):
    class Broken:
        async def search(self, task):
            raise TimeoutError

    assert (
        asyncio.run(
            process(
                db,
                storage.jobs(db, "r", False, 1),
                Broken(),
                Settings(retries=1, delay=0),
            )
        )
        == 1
    )
    assert storage.jobs(db, "r", True, 0)[0]["attempts"] == 2
