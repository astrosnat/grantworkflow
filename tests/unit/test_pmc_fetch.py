import httpx
import pytest

from grantworkflow.models import NotAvailable, SourceDown
from grantworkflow.papers.pmc import InvalidIdentifier, PmcSource

DOI = "10.9999/synthetic.1"


@pytest.fixture
def pmc(make_http, load_fixture):
    """A pretend PMC holding PMC9000001 in versions 1 and 10."""

    def build(ids=("9000001",), doi=DOI, versions=("1", "10"), fail=None, xml="all_agencies", **meta):
        requests = []

        def handler(request):
            requests.append(request)
            url = request.url
            if fail and fail[0] in str(url):
                return httpx.Response(fail[1])
            if "esearch" in url.path:
                return httpx.Response(200, json={"esearchresult": {"count": "1", "idlist": list(ids)}})
            if url.path == "/":
                prefix = url.params["prefix"]
                known = versions if prefix == "PMC9000001." else ()
                found = "".join(
                    f"<CommonPrefixes><Prefix>{prefix}{v}/</Prefix></CommonPrefixes>" for v in known
                )
                body = f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{found}</ListBucketResult>'
                return httpx.Response(200, content=body)
            if url.path.endswith(".json"):
                details = {"doi": doi, "pmid": 123, "license_code": "CC BY", "is_retracted": False}
                return httpx.Response(200, json=details | meta)
            return httpx.Response(200, content=load_fixture(f"papers/{xml}.xml"))

        source = PmcSource(make_http(handler))
        source.requests = requests
        return source

    return build


@pytest.mark.parametrize(
    "identifier",
    [
        "PMC9000001",
        " pmc9000001 ",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC9000001/",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9000001/?report=reader",
        DOI,
        f"doi:{DOI}",
        f"https://doi.org/{DOI}",
        f"https://www.pnas.org/doi/full/{DOI}?af=R",
        "https://doi.org/10.9999%2Fsynthetic.1",
    ],
)
def test_accepted_identifiers(pmc, identifier):
    paper = pmc().fetch(identifier)
    assert paper.pmcid == "PMC9000001"
    assert paper.source_url == "https://pmc.ncbi.nlm.nih.gov/articles/PMC9000001/"
    assert (paper.doi, paper.pmid, paper.licence) == (DOI, "123", "CC BY")
    assert paper.source_names == ("pmc",)


@pytest.mark.parametrize("identifier", ["", "hello", "PMC", "12345", "https://example.org/", "PMC1/../x"])
def test_rejected_identifiers(pmc, identifier):
    source = pmc()
    with pytest.raises(InvalidIdentifier):
        source.fetch(identifier)
    assert source.requests == []


def test_latest_version_is_used(pmc):
    source = pmc()
    assert source.fetch("PMC9000001").version == 10
    assert "/PMC9000001.10/PMC9000001.10.xml" in [r.url.path for r in source.requests]


def test_doi_search_result_must_have_the_requested_doi(pmc):
    with pytest.raises(NotAvailable):
        pmc(doi="10.9999/something.else").fetch(DOI)
    assert pmc(doi=DOI.upper()).fetch(DOI).pmcid == "PMC9000001"


def test_doi_not_in_dataset(pmc):
    with pytest.raises(NotAvailable):
        pmc(ids=()).fetch(DOI)


def test_paper_not_in_dataset(pmc):
    with pytest.raises(NotAvailable):
        pmc(versions=()).fetch("PMC9000001")
    with pytest.raises(NotAvailable):
        pmc(fail=(".xml", 404)).fetch("PMC9000001")


@pytest.mark.parametrize("part", ["esearch", "prefix", ".json", ".xml"])
def test_outage_is_not_reported_as_missing(pmc, part):
    with pytest.raises(SourceDown):
        pmc(fail=(part, 503)).fetch(DOI)


def test_retraction(pmc):
    assert pmc(is_retracted=True).fetch("PMC9000001").retracted
    assert not pmc().fetch("PMC9000001").retracted


def test_unreadable_paper(pmc):
    with pytest.raises(NotAvailable, match="read"):
        pmc(xml="malicious").fetch("PMC9000001")
