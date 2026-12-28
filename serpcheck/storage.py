import csv
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .data import domain, position, read_table

Key = tuple[str, str, str]
WHERE = " WHERE run_id=? AND keyword=? AND geo=?"


def setup(db: sqlite3.Connection) -> None:
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS geos(
        geo TEXT PRIMARY KEY, locale TEXT, tz TEXT, hl TEXT, gl TEXT, proxy_country TEXT);
    CREATE TABLE IF NOT EXISTS tasks(
        run_id TEXT, keyword TEXT, geo TEXT,
        status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, error TEXT,
        PRIMARY KEY(run_id, keyword, geo));
    CREATE TABLE IF NOT EXISTS targets(
        run_id TEXT, keyword TEXT, geo TEXT, domain TEXT,
        PRIMARY KEY(run_id, keyword, geo, domain));
    CREATE TABLE IF NOT EXISTS results(
        run_id TEXT, keyword TEXT, geo TEXT, domain TEXT,
        position INTEGER, url TEXT, checked_at TEXT,
        PRIMARY KEY(run_id, keyword, geo, domain));
    CREATE TABLE IF NOT EXISTS providers(run_id TEXT PRIMARY KEY, provider TEXT);
    """)


def initialize(
    db: sqlite3.Connection, run: str, keywords: Path, geos: Path, provider: str
) -> None:
    known = set()
    with db:
        db.execute("INSERT OR IGNORE INTO providers VALUES (?,?)", (run, provider))
        if source(db, run) != provider:
            raise ValueError("Provider mismatch")
        for g in read_table(geos):
            code = g["geo"].lower()
            locale = g["locale"]
            if not code or not locale or not g["tz"] or code in known:
                raise ValueError("Invalid geo")
            known.add(code)
            values = (
                code,
                locale,
                g["tz"],
                g.get("hl") or locale.split("-")[0],
                (g.get("gl") or code).lower(),
                (g.get("proxy_country") or code).lower(),
            )
            old = db.execute("SELECT * FROM geos WHERE geo=?", (code,)).fetchone()
            if old and tuple(old) != values:
                raise ValueError("Conflicting geo settings")
            db.execute("INSERT OR IGNORE INTO geos VALUES (?,?,?,?,?,?)", values)
        for row in read_table(keywords):
            geo = row["geo"].lower()
            word = " ".join(row["keyword"].split())
            if geo not in known or not word:
                raise ValueError("Invalid keyword or unknown geo")
            key = (run, word, geo)
            db.execute(
                "INSERT OR IGNORE INTO tasks(run_id,keyword,geo) VALUES (?,?,?)", key
            )
            if db.execute(
                "INSERT OR IGNORE INTO targets VALUES (?,?,?,?)",
                (*key, domain(row["domain"])),
            ).rowcount:
                db.execute("DELETE FROM results" + WHERE, key)
                db.execute("UPDATE tasks SET status='pending',error=NULL" + WHERE, key)


def source(db: sqlite3.Connection, run: str) -> str:
    row = db.execute("SELECT provider FROM providers WHERE run_id=?", (run,)).fetchone()
    return row[0] if row else "google"


def jobs(
    db: sqlite3.Connection, run: str, retry: bool, limit: int
) -> list[sqlite3.Row]:
    return db.execute(
        """SELECT tasks.*,geos.* FROM tasks JOIN geos USING(geo)
    WHERE run_id=? AND (status='pending' OR (? AND status='error'))
    ORDER BY keyword,geo LIMIT ?""",
        (run, retry, limit or -1),
    ).fetchall()


def save(
    db: sqlite3.Connection, key: Key, urls: list[str], attempts: int, error: str | None
) -> None:
    with db:
        if not error:
            now = datetime.now(UTC).isoformat()
            for (target,) in db.execute("SELECT domain FROM targets" + WHERE, key):
                db.execute(
                    "INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?,?)",
                    (*key, target, *position(urls, target), now),
                )
        db.execute(
            "UPDATE tasks SET status=?, attempts=attempts+?, error=?" + WHERE,
            ("error" if error else "done", attempts, error, *key),
        )


def export(db: sqlite3.Connection, run: str, out: Path) -> None:
    rows = db.execute(
        """SELECT run_id,keyword,geo,domain,position,url,checked_at,status
    FROM targets JOIN tasks USING(run_id,keyword,geo)
    LEFT JOIN results USING(run_id,keyword,geo,domain)
    WHERE run_id=? ORDER BY geo,keyword,domain""",
        (run,),
    )
    with out.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            "run_id keyword geo domain position url checked_at task_status".split()
        )
        for row in rows:
            writer.writerow(
                [
                    "'" + v
                    if isinstance(v, str)
                    and v.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                    else v
                    for v in row
                ]
            )
