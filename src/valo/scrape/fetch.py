"""Polite HTTP fetching with a raw-HTML cache.

Rules this module enforces:
- A page already in the cache is never downloaded again (unless refresh=True).
- At most one request every REQUEST_DELAY_SECONDS.
- robots.txt is checked once per host; disallowed URLs raise instead of fetching.
- 429 / 5xx responses back off and retry; a 403 stops immediately, because it
  usually means the site is blocking us and we should not push past that.
"""
from __future__ import annotations

import hashlib
import logging
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import requests

from valo import config

log = logging.getLogger(__name__)


class BlockedError(RuntimeError):
    """The site refused us (403, or robots.txt disallows). Do not work around it."""


class Fetcher:
    def __init__(
        self,
        cache_dir: Path = config.RAW_HTML_DIR,
        delay: float = config.REQUEST_DELAY_SECONDS,
        session: requests.Session | None = None,
        check_robots: bool = True,
        cookies: dict[str, str] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.delay = delay
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": config.USER_AGENT})
        if cookies:
            self.session.headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        self.check_robots = check_robots
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._last_request = 0.0

    # ---- cache -----------------------------------------------------------
    def cache_path(self, url: str) -> Path:
        parsed = urlparse(url)
        slug = (parsed.path.strip("/") or "index").replace("/", "__")[:120]
        digest = hashlib.sha1(url.encode()).hexdigest()[:10]
        return self.cache_dir / parsed.netloc / f"{slug}__{digest}.html"

    def cached(self, url: str) -> str | None:
        path = self.cache_path(url)
        return path.read_text(encoding="utf-8") if path.exists() else None

    # ---- robots ----------------------------------------------------------
    def _allowed(self, url: str) -> bool:
        if not self.check_robots:
            return True
        parsed = urlparse(url)
        host = f"{parsed.scheme}://{parsed.netloc}"
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                resp = self.session.get(f"{host}/robots.txt", timeout=config.REQUEST_TIMEOUT_SECONDS)
                rp.parse(resp.text.splitlines() if resp.ok else [])
            except requests.RequestException:
                rp.parse([])  # unreachable robots.txt -> treat as allow-all, per convention
            self._robots[host] = rp
        return self._robots[host].can_fetch(config.USER_AGENT, url)

    # ---- fetch -----------------------------------------------------------
    def _wait(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)
        self._last_request = time.monotonic()

    def get(self, url: str, refresh: bool = False) -> str:
        if not refresh:
            hit = self.cached(url)
            if hit is not None:
                return hit
        resp = self._request(url)
        path = self.cache_path(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(resp.text, encoding="utf-8")
        return resp.text

    def download(self, url: str, dest: Path) -> Path:
        """Save a binary file (e.g. a team logo) to `dest`, unless it is already there."""
        dest = Path(dest)
        if dest.exists():
            return dest
        resp = self._request(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(resp.content)
        tmp.replace(dest)
        return dest

    def _request(self, url: str) -> requests.Response:
        if not self._allowed(url):
            raise BlockedError(f"robots.txt disallows {url}")
        for attempt in range(1, config.MAX_RETRIES + 1):
            self._wait()
            try:
                resp = self.session.get(url, timeout=config.REQUEST_TIMEOUT_SECONDS)
            except requests.RequestException as exc:
                log.warning("request failed (%s), attempt %d: %s", url, attempt, exc)
                time.sleep(self.delay * 2 ** attempt)
                continue
            if resp.status_code == 403:
                raise BlockedError(
                    f"403 from {url}. Stop and scrape less often, rather than retrying from elsewhere."
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = float(resp.headers.get("Retry-After", self.delay * 2 ** attempt))
                log.warning("%s from %s, backing off %.0fs", resp.status_code, url, wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp
        raise RuntimeError(f"giving up on {url} after {config.MAX_RETRIES} attempts")
