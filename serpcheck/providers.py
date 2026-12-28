import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from sqlite3 import Row
from typing import Any, Protocol
from urllib.parse import unquote, urlencode, urlsplit

from .config import DEMO, Settings
from .data import parse


class Restricted(Exception):
    pass


class Provider(Protocol):
    async def search(self, task: Row) -> list[str]: ...


class Mock:
    async def search(self, task: Row) -> list[str]:
        file = {"lunar pencils": "lunar.html", "solar notebooks": "solar.html"}[
            task["keyword"]
        ]
        return parse((DEMO / file).read_text(encoding="utf8"))


def check_access(status: int, url: str, html: str) -> None:
    if status in (401, 403, 429) or any(
        token in (url + " " + html).lower()
        for token in (
            "consent.google.",
            "google.com/sorry",
            "captcha",
            "unusual traffic",
            "before you continue to google",
        )
    ):
        raise Restricted
    if status >= 500:
        raise ConnectionError
    if status >= 400:
        raise ValueError("HTTP error")


class Google:
    def __init__(self, browser: Any, settings: Settings) -> None:
        self.browser = browser
        self.cfg = settings

    async def search(self, task: Row) -> list[str]:
        from playwright.async_api import TimeoutError as BrowserTimeout

        options = {"locale": task["locale"], "timezone_id": task["tz"]}
        template = os.getenv("PROXY_TEMPLATE")
        if template:
            proxy = urlsplit(template.replace("{country}", task["proxy_country"]))
            if not proxy.hostname or "{" in template.replace("{country}", ""):
                raise ValueError("Invalid proxy")
            options["proxy"] = {
                "server": f"{proxy.scheme}://{proxy.hostname}:{proxy.port or 80}",
                "username": unquote(proxy.username or ""),
                "password": unquote(proxy.password or ""),
            }
        urls = []
        async with await self.browser.new_context(**options) as context:
            page = await context.new_page()
            for number in range(self.cfg.pages):
                if number:
                    await asyncio.sleep(self.cfg.delay)
                params = urlencode(
                    dict(
                        q=task["keyword"],
                        hl=task["hl"],
                        gl=task["gl"],
                        start=10 * number,
                    )
                )
                try:
                    response = await page.goto(
                        "https://www.google.com/search?" + params,
                        wait_until="domcontentloaded",
                    )
                    check_access(
                        response.status if response else 0,
                        page.url,
                        await page.content(),
                    )
                    fragment = await page.locator("#rso").inner_html(timeout=5000)
                except BrowserTimeout as exc:
                    check_access(0, page.url, await page.content())
                    raise TimeoutError from exc
                urls.extend(u for u in parse(fragment) if u not in urls)
                if (
                    len(urls) >= self.cfg.top
                    or not await page.locator("#pnnext").count()
                ):
                    break
        return urls


@asynccontextmanager
async def provider(name: str, cfg: Settings) -> AsyncIterator[Provider]:
    if name == "mock":
        yield Mock()
        return
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        async with await pw.chromium.launch(headless=not cfg.headed) as browser:
            yield Google(browser, cfg)
