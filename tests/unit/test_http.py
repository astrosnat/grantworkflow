from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from grantworkflow.http import FetchFailed, HttpClient

NIH = "https://api.reporter.nih.gov/v2/projects/search"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"


class FakeTime:
    """A clock that moves only when something sleeps."""

    def __init__(self):
        self.seconds = 0.0
        self.sleeps = []
        self.start = datetime(2026, 12, 29, tzinfo=UTC)

    def monotonic(self):
        return self.seconds

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.seconds += seconds

    def now(self):
        return self.start + timedelta(seconds=self.seconds)


class Server:
    """Answers with each reply in turn, then repeats the last one."""

    def __init__(self, time, *replies):
        self.time = time
        self.replies = list(replies)
        self.requests = []
        self.times = []

    def __call__(self, request):
        self.requests.append(request)
        self.times.append(self.time.seconds)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        status, body, headers = (*reply, {})[:3]
        return httpx.Response(status, content=body, headers=headers)


@pytest.fixture
def time():
    return FakeTime()


@pytest.fixture
def make(tmp_path, time):
    def build(*replies, **options):
        server = Server(time, *replies)
        client = HttpClient(
            tmp_path / "cache",
            transport=httpx.MockTransport(server),
            monotonic=time.monotonic,
            sleep=time.sleep,
            now=time.now,
            **options,
        )
        return client, server

    return build


# --- Rate limit ---


def test_same_host_waits_one_second_between_requests(make):
    client, server = make((200, b"ok"))
    for n in range(3):
        client.get(NIH, {"n": n})
    assert server.times == [0, 1, 2]


def test_different_hosts_do_not_wait_for_each_other(make):
    client, server = make((200, b"ok"))
    client.get("https://a.example/")
    client.get("https://b.example/")
    assert server.times == [0, 0]


# --- Retries ---


@pytest.mark.parametrize(
    "failure",
    [
        (429, b""),
        (500, b""),
        (503, b""),
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("refused"),
        (200, b"not gzip", {"Content-Encoding": "gzip"}),
    ],
)
def test_temporary_failure_is_retried(make, failure):
    client, server = make(failure, (200, b"ok"))
    assert client.get(NIH).content == b"ok"
    assert len(server.requests) == 2


def test_gives_up_after_three_retries_with_growing_delays(make):
    client, server = make((503, b""))
    with pytest.raises(FetchFailed) as error:
        client.get(NIH)
    assert server.times == [0, 1, 3, 7]
    assert error.value.status == 503
    assert "api.reporter.nih.gov" in error.value.reason


@pytest.mark.parametrize("status", [301, 400, 403, 404])
def test_permanent_failure_is_not_retried(make, status):
    client, server = make((status, b"", {"Location": "https://elsewhere.example/"}))
    with pytest.raises(FetchFailed) as error:
        client.get(NIH)
    assert error.value.status == status
    assert len(server.requests) == 1


def test_retry_after_seconds_is_honoured(make):
    client, server = make((429, b"", {"Retry-After": "20"}), (200, b"ok"))
    client.get(NIH)
    assert server.times == [0, 20]


def test_retry_after_date_is_honoured(make, time):
    when = format_datetime(time.start + timedelta(seconds=30), usegmt=True)
    client, server = make((503, b"", {"Retry-After": when}), (200, b"ok"))
    client.get(NIH)
    assert server.times == [0, 30]


@pytest.mark.parametrize("value", ["nonsense", "-5", "nan", ""])
def test_unusable_retry_after_falls_back_to_normal_delay(make, value):
    client, server = make((429, b"", {"Retry-After": value}), (200, b"ok"))
    client.get(NIH)
    assert server.times == [0, 1]


def test_very_long_retry_after_fails_instead_of_waiting_or_retrying_early(make):
    client, server = make((429, b"", {"Retry-After": "3600"}))
    with pytest.raises(FetchFailed, match="3600"):
        client.get(NIH)
    assert len(server.requests) == 1


# --- Cache ---


def test_cached_answer_keeps_its_original_retrieval_time(make, time):
    client, server = make((200, b'{"a": 1}'))
    first = client.get(NIH, {"q": "x"})
    time.sleep(3600)
    second = client.get(NIH, {"q": "x"})
    assert len(server.requests) == 1
    assert second.json() == {"a": 1}
    assert second.retrieved_at == first.retrieved_at == time.start
    assert (first.from_cache, second.from_cache) == (False, True)


def test_cache_is_shared_between_clients(make):
    first, _ = make((200, b"\x00\nbinary"))
    first.get(NIH)
    second, server = make((200, b"other"))
    assert second.get(NIH).content == b"\x00\nbinary"
    assert server.requests == []


def test_old_cache_entry_is_fetched_again(make, time):
    client, server = make((200, b"old"), (200, b"new"))
    client.get(NIH)
    time.sleep(8 * 24 * 3600)
    assert client.get(NIH).content == b"new"


def test_requests_that_differ_are_cached_separately(make):
    client, server = make((200, b"1"), (200, b"2"), (200, b"3"), (200, b"4"))
    assert client.get(NIH, {"q": "a"}).content == b"1"
    assert client.get(NIH, {"q": "b"}).content == b"2"
    assert client.post_json(NIH, {"q": "a"}).content == b"3"
    assert client.post_json(NIH, {"q": "b"}).content == b"4"
    assert server.requests[2].headers["content-type"] == "application/json"


def test_failure_is_not_cached(make):
    client, _ = make((404, b"missing"), (200, b"ok"))
    with pytest.raises(FetchFailed):
        client.get(NIH)
    assert client.get(NIH).content == b"ok"


def test_unreadable_answer_is_a_failure_and_is_not_cached(make):
    client, _ = make((200, b"<html>maintenance</html>"), (200, b'{"ok": true}'))
    with pytest.raises(FetchFailed, match="unreadable"):
        client.get(NIH, expect_json=True)
    assert client.get(NIH, expect_json=True).json() == {"ok": True}


def test_damaged_cache_file_is_ignored(make, tmp_path):
    client, _ = make((200, b"first"), (200, b"second"))
    client.get(NIH)
    [entry] = [p for p in (tmp_path / "cache").rglob("*") if p.is_file()]
    entry.write_bytes(b"not a cache entry")
    assert client.get(NIH).content == b"second"


# --- Identity ---


def test_default_requests_identify_neither_user_nor_project(make):
    client, server = make((200, b"ok"))
    client.get(NCBI, {"term": "x"})
    request = server.requests[0]
    assert request.headers["user-agent"] == "research-client"
    assert dict(request.url.params) == {"term": "x"}


def test_contact_and_key_go_to_ncbi_only(make):
    client, server = make((200, b"ok"), contact="me@example.org", ncbi_api_key="SECRET")
    client.get(NCBI, {"term": "x"})
    for url in [
        NIH,
        "https://pmc-oa-opendata.s3.amazonaws.com/x",
        "https://ncbi.nlm.nih.gov.evil.example/",
        "http://eutils.ncbi.nlm.nih.gov/",
    ]:
        client.get(url)
    assert dict(server.requests[0].url.params) == {
        "term": "x",
        "tool": "research-client",
        "email": "me@example.org",
        "api_key": "SECRET",
    }
    for request in server.requests[1:]:
        sent = str(request.url) + str(request.headers) + request.content.decode()
        assert "SECRET" not in sent and "example.org" not in sent


def test_contact_and_key_are_not_stored_or_reported(make, tmp_path):
    client, _ = make((200, b"ok"), (404, b""), contact="me@example.org", ncbi_api_key="SECRET")
    response = client.get(NCBI, {"term": "x"})
    with pytest.raises(FetchFailed) as error:
        client.get(NCBI, {"term": "y"})
    stored = b"".join(p.read_bytes() for p in (tmp_path / "cache").rglob("*") if p.is_file())
    seen = stored.decode() + response.url + error.value.reason
    assert "SECRET" not in seen and "example.org" not in seen
    assert response.url == NCBI + "?term=x"
