"""Open-access papers from the PMC Article Datasets, found through NCBI E-utilities."""

import re
from urllib.parse import unquote

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from grantworkflow.http import FetchFailed, HttpClient, Response
from grantworkflow.jats import UnreadableArticle, parse_article
from grantworkflow.models import NotAvailable, Paper, SourceDown

_SEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
_DATASET = "https://pmc-oa-opendata.s3.amazonaws.com/"
_PMCID = re.compile(r"PMC\d+", re.IGNORECASE)
_PMC_ADDRESS = re.compile(
    r"https?://(?:pmc\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov/pmc)/articles/(PMC\d+)(?:[/?#].*)?",
    re.IGNORECASE,
)
_DOI = re.compile(r"(?:doi:\s*|https?://[^\s?#]+?/)?(10\.\d{4,9}/[^\s?#\"]+)(?:[?#].*)?", re.IGNORECASE)


class InvalidIdentifier(ValueError):
    """Not a PMCID, a DOI, or a web address containing one."""


def parse_identifier(identifier: str) -> tuple[str | None, str | None]:
    """Return (PMCID, None) or (None, DOI)."""
    text = unquote(identifier.strip())
    if _PMCID.fullmatch(text):
        return text.upper(), None
    if match := _PMC_ADDRESS.fullmatch(text):
        return match[1].upper(), None
    if match := _DOI.fullmatch(text):
        return None, match[1].rstrip("/.")
    raise InvalidIdentifier(f"Not a PMCID, DOI or article address: {identifier!r}")


class PmcSource:
    def __init__(self, http: HttpClient):
        self._http = http

    def fetch(self, identifier: str) -> Paper:
        pmcid, doi = parse_identifier(identifier)
        if pmcid:
            return self._download(pmcid)
        for candidate in self._find_doi(doi):
            # The search can fall back to matching any text, so the DOI is confirmed.
            details = self._details(candidate, self._latest_version(candidate))
            if (details.get("doi") or "").casefold() == doi.casefold():
                return self._download(candidate)
        raise NotAvailable(f"DOI {doi} is not in the PMC open-access dataset")

    # --- Steps ---

    def _find_doi(self, doi: str) -> list[str]:
        query = {"db": "pmc", "retmode": "json", "retmax": "5", "term": f'"{doi}"[doi]'}
        response = self._get(_SEARCH, query, expect_json=True)
        try:
            return [f"PMC{int(n)}" for n in response.json()["esearchresult"]["idlist"]]
        except (KeyError, TypeError, ValueError):
            raise SourceDown("The PMC search sent an answer in an unexpected form") from None

    def _latest_version(self, pmcid: str) -> int:
        query = {"list-type": "2", "delimiter": "/", "prefix": f"{pmcid}."}
        response = self._get(_DATASET, query)
        try:
            listing = ET.fromstring(response.content)
        except (ET.ParseError, DefusedXmlException):
            raise SourceDown("The PMC dataset sent an unreadable listing") from None
        versions = [
            int(match[1])
            for element in listing.iter()
            if element.tag.rpartition("}")[2] == "Prefix"
            and (match := re.fullmatch(rf"{pmcid}\.(\d+)/", element.text or ""))
        ]
        if not versions:
            raise NotAvailable(f"{pmcid} is not in the PMC open-access dataset")
        return max(versions)

    def _details(self, pmcid: str, version: int) -> dict:
        details = self._get_file(pmcid, version, "json", expect_json=True).json()
        if not isinstance(details, dict):
            raise SourceDown("The PMC dataset sent article details in an unexpected form")
        return details

    def _download(self, pmcid: str) -> Paper:
        version = self._latest_version(pmcid)
        details = self._details(pmcid, version)
        article = self._get_file(pmcid, version, "xml")
        pmid = details.get("pmid")
        try:
            return parse_article(
                article.content,
                pmcid=pmcid,
                version=version,
                source_url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
                source_names=("pmc",),
                doi=details.get("doi"),
                pmid=str(pmid) if pmid else None,
                licence=details.get("license_code"),
                retracted=bool(details.get("is_retracted")),
            )
        except UnreadableArticle as error:
            raise NotAvailable(str(error)) from None

    # --- Requests ---

    def _get_file(self, pmcid: str, version: int, kind: str, **options) -> Response:
        name = f"{pmcid}.{version}"
        try:
            return self._http.get(f"{_DATASET}{name}/{name}.{kind}", **options)
        except FetchFailed as error:
            if error.status == 404:
                raise NotAvailable(f"The PMC dataset has no {kind} file for {pmcid}") from None
            raise SourceDown(error.reason) from None

    def _get(self, url: str, params: dict, **options) -> Response:
        try:
            return self._http.get(url, params, **options)
        except FetchFailed as error:
            raise SourceDown(error.reason) from None
