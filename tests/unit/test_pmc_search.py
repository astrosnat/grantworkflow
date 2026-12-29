import httpx
import pytest

from grantworkflow.models import Criteria, SourceDown
from grantworkflow.papers import pmc
from grantworkflow.papers.pmc import InvalidQuery, PmcSource


@pytest.fixture
def search(make_http):
    """Search a pretend PMC holding papers 1 to total. Returns the result and the requests."""

    def run(query="priming", name="pmc", total=30, limit=10, extra=None, reply=None, **dates):
        requests = []

        def handler(request):
            requests.append(request.url.params)
            if reply is not None:
                return reply(len(requests))
            start, size = (int(request.url.params[k]) for k in ("retstart", "retmax"))
            ids = [str(n) for n in range(start + 1, min(start + size, total) + 1)]
            answer = {"count": str(total), "idlist": ids} | (extra or {})
            return httpx.Response(200, json={"esearchresult": answer})

        source = PmcSource(make_http(handler), name)
        found = source.search(Criteria(query, (name,), limit, **dates))
        return found, requests

    return run


def test_results_and_total(search):
    found, requests = search(limit=3)
    assert found.identifiers == ("PMC1", "PMC2", "PMC3")
    assert found.total == 30
    assert requests[0]["db"] == "pmc" and requests[0]["sort"] == "relevance"
    assert requests[0]["term"] == "(priming) AND open access[filter]"


def test_pnas_is_limited_to_its_journal(search):
    _, requests = search(name="pnas")
    assert '"Proc Natl Acad Sci U S A"[journal]' in requests[0]["term"]


def test_unknown_source(make_http):
    with pytest.raises(ValueError):
        PmcSource(make_http(None), "elsewhere")


@pytest.mark.parametrize(
    ("date_from", "date_to", "expected"),
    [
        ("2020", None, "2020/01/01:3000[pdat]"),
        (None, "2020", "1800:2020/12/31[pdat]"),
        ("2020-02", "2020-02", "2020/02/01:2020/02/29[pdat]"),
        ("2020-02-03", "2021-04-05", "2020/02/03:2021/04/05[pdat]"),
    ],
)
def test_partial_dates_cover_the_whole_period(search, date_from, date_to, expected):
    _, requests = search(date_from=date_from, date_to=date_to)
    assert requests[0]["term"].endswith(f" AND {expected}")


@pytest.mark.parametrize("value", ["20", "2020-13", "2020-02-30", "2020/01/01", "last year", "", "２０２０"])
def test_invalid_dates(value):
    with pytest.raises(ValueError):
        Criteria("priming", ("pmc",), 10, date_from=value)


@pytest.mark.parametrize(
    "options",
    [{"limit": 0}, {"query": "  "}, {"sources": ()}, {"date_from": "2021", "date_to": "2020"}],
)
def test_invalid_criteria(options):
    with pytest.raises(ValueError):
        Criteria(**({"query": "priming", "sources": ("pmc",), "limit": 10} | options))


def test_paging(search, monkeypatch):
    monkeypatch.setattr(pmc, "PAGE_SIZE", 4)
    found, requests = search(limit=10)
    assert found.identifiers == tuple(f"PMC{n}" for n in range(1, 11))
    assert [(r["retstart"], r["retmax"]) for r in requests] == [("0", "4"), ("4", "4"), ("8", "2")]


def test_paging_stops_at_the_last_result(search, monkeypatch):
    monkeypatch.setattr(pmc, "PAGE_SIZE", 4)
    found, requests = search(limit=10, total=4)
    assert len(found.identifiers) == 4 and len(requests) == 1
    # A count larger than what is delivered must not loop forever.
    found, requests = search(limit=10, extra={"idlist": []})
    assert found.identifiers == () and len(requests) == 1


def test_special_characters_are_sent_unchanged(search):
    query = 'β-amyloid & "p < .05" #1 + 50%'
    _, requests = search(query)
    assert requests[0]["term"] == f"({query}) AND open access[filter]"


@pytest.mark.parametrize("query", ["foo) OR (bar", 'priming "unclosed', "(priming", "priming[title", "()", "?!"])
def test_queries_that_would_change_the_search_are_rejected(search, query):
    with pytest.raises(InvalidQuery):
        search(query)


@pytest.mark.parametrize("query", ['"smile :) (sic"', "(a OR b) AND c[title]"])
def test_balanced_queries_are_accepted(search, query):
    search(query)


def test_empty_result(search):
    found, _ = search(total=0)
    assert (found.identifiers, found.total) == ((), 0)


@pytest.mark.parametrize(
    "extra",
    [
        {"errorlist": {"phrasesnotfound": ["zzqq"], "fieldsnotfound": []}},
        {"errorlist": {"phrasesnotfound": [], "fieldsnotfound": ["zzqq"]}},
        {"warninglist": {"quotedphrasesnotfound": ["zzqq"]}},
    ],
)
def test_ignored_terms_are_not_silently_dropped(search, extra):
    # PMC drops what it does not know and returns a much broader result.
    with pytest.raises(InvalidQuery, match="zzqq"):
        search(extra=extra)
    # With no results nothing wrong can be audited, so this is an ordinary empty result.
    found, _ = search(total=0, extra=extra)
    assert "zzqq" in found.notes[0]


def test_unknown_tag_is_rejected(search):
    # Seen live: priming[titel] returns every match for "priming" with this empty list.
    extra = {"errorlist": {"phrasesnotfound": [], "fieldsnotfound": []}}
    with pytest.raises(InvalidQuery, match="tag"):
        search("priming[titel]", extra=extra)
    assert search(total=0, extra=extra)[0].identifiers == ()


def test_harmless_warnings_become_notes(search):
    warnings = {"phrasesignored": ["of"], "outputmessages": ["%", "No items found."]}
    found, _ = search(extra={"warninglist": warnings})
    assert found.notes == ("PMC ignored: of, %",)


@pytest.mark.parametrize(
    "body",
    [{"esearchresult": {"ERROR": "Search Backend failed"}}, {"error": "x"}, [], {"esearchresult": {}}],
)
def test_failed_search_is_an_outage(search, body):
    with pytest.raises(SourceDown):
        search(reply=lambda n: httpx.Response(200, json=body))
    with pytest.raises(SourceDown):
        search(reply=lambda n: httpx.Response(503))


def test_failed_search_is_not_kept_in_the_cache(make_http):
    answers = [{"ERROR": "Search Backend failed"}, {"count": "1", "idlist": ["7"]}]
    source = PmcSource(
        make_http(lambda r: httpx.Response(200, json={"esearchresult": answers.pop(0)}))
    )
    criteria = Criteria("priming", ("pmc",), 10)
    with pytest.raises(SourceDown):
        source.search(criteria)
    assert source.search(criteria).identifiers == ("PMC7",)
