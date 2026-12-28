import csv
import re
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def read_table(path: Path) -> list[dict[str, str]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        with closing(load_workbook(path, read_only=True, data_only=True)) as book:
            rows = list(book.active.values)
    else:
        with path.open(encoding="utf-8-sig", newline="") as f:
            header = f.readline()
            f.seek(0)
            rows = list(
                csv.reader(f, delimiter=max(",;\t", key=header.count), strict=True)
            )
    if not rows:
        raise ValueError("Empty table")
    keys = [str(k or "").strip().lower() for k in rows[0]]
    if "" in keys or len(set(keys)) != len(keys):
        raise ValueError("Invalid header")
    result = []
    for row in rows[1:]:
        cells = ["" if v is None else str(v).strip() for v in row]
        if any(cells):
            result.append(dict(zip(keys, cells, strict=True)))
    if not result:
        raise ValueError("No rows")
    return result


def domain(value: str) -> str:
    value = value.strip()
    u = urlsplit(value if "://" in value or value.startswith("//") else "//" + value)
    if (
        u.scheme not in ("", "http", "https")
        or u.username is not None
        or not u.hostname
        or u.port == 0
    ):
        raise ValueError("Invalid host")
    host = (
        u.hostname.encode("idna")
        .decode()
        .lower()
        .removesuffix(".")
        .removeprefix("www.")
    )
    if (
        len(host) > 253
        or "." not in host
        or host.split(".")[-1].isdigit()
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        )
    ):
        raise ValueError("Invalid domain")
    return host


def position(urls: list[str], target: str) -> tuple[int | None, str | None]:
    for i, url in enumerate(urls, 1):
        host = domain(url)
        if host == target or host.endswith("." + target):
            return i, url
    return None, None


class Links(HTMLParser):
    href = ""

    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.href = dict(attrs).get("href") or ""
        if tag != "h3":
            return
        url = self.href
        try:
            u = urlsplit(url)
            if u.path == "/url" and u.hostname in (
                None,
                "www.google.com",
                "google.com",
            ):
                q = parse_qs(u.query)
                url = (q.get("q") or q.get("url") or [""])[0]
            if (
                urlsplit(url).scheme in ("http", "https")
                and domain(url)
                and url not in self.urls
            ):
                self.urls.append(url)
        except ValueError:
            pass


def parse(fragment: str) -> list[str]:
    parser = Links()
    parser.feed(fragment)
    parser.close()
    if not parser.urls:
        raise ValueError("No organic links")
    return parser.urls
