import pytest

from valo.scrape.fetch import BlockedError, Fetcher


class FakeResponse:
    def __init__(self, status: int, text: str = "", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}
        self.ok = status < 400

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls, self.headers = list(responses), [], {}

    def get(self, url, timeout=None):
        self.calls.append(url)
        return self.responses.pop(0)


def test_cache_hit_skips_network(tmp_path):
    session = FakeSession([FakeResponse(200, "<html>page</html>")])
    f = Fetcher(cache_dir=tmp_path, delay=0, session=session, check_robots=False)
    url = "https://www.vlr.gg/353177"
    assert f.get(url) == "<html>page</html>"
    assert f.get(url) == "<html>page</html>"
    assert session.calls == [url]                      # second call came from the cache
    assert f.cache_path(url).name.startswith("353177__")


def test_403_stops_instead_of_retrying(tmp_path):
    session = FakeSession([FakeResponse(403)])
    f = Fetcher(cache_dir=tmp_path, delay=0, session=session, check_robots=False)
    with pytest.raises(BlockedError):
        f.get("https://www.vlr.gg/1")
    assert len(session.calls) == 1


def test_robots_disallow_is_respected(tmp_path):
    robots = FakeResponse(200, "User-agent: *\nDisallow: /")
    session = FakeSession([robots])
    f = Fetcher(cache_dir=tmp_path, delay=0, session=session)
    with pytest.raises(BlockedError):
        f.get("https://www.vlr.gg/1")


def test_429_backs_off_then_succeeds(tmp_path):
    session = FakeSession([FakeResponse(429, headers={"Retry-After": "0"}), FakeResponse(200, "ok")])
    f = Fetcher(cache_dir=tmp_path, delay=0, session=session, check_robots=False)
    assert f.get("https://www.vlr.gg/2") == "ok"
