"""Open-access papers from the PMC Article Datasets, found through NCBI E-utilities."""

import re
from urllib.parse import unquote

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from grantworkflow.http import FetchFailed, HttpClient, Response
from grantworkflow.jats import UnreadableArticle, parse_article
from grantworkflow.models import (
    Criteria,
    NotAvailable,
    Paper,
    SearchResult,
    SourceDown,
    date_bounds,
)

_SEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
_DATASET = "https://pmc-oa-opendata.s3.amazonaws.com/"
# What each source adds to a search. Both are served by PMC.
SOURCES = {"pmc": "", "pnas": ' AND "Proc Natl Acad Sci U S A"[journal]'}
PAGE_SIZE = 500
_PMCID = re.compile(r"PMC\d+", re.IGNORECASE)
_PMC_ADDRESS = re.compile(
    r"https?://(?:pmc\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov/pmc)/articles/(PMC\d+)(?:[/?#].*)?",
    re.IGNORECASE,
)
_DOI = re.compile(r"(?:doi:\s*|https?://[^\s?#]+?/)?(10\.\d{4,9}/[^\s?#\"]+)(?:[?#].*)?", re.IGNORECASE)


class InvalidIdentifier(ValueError):
    """Not a PMCID, a DOI, or a web address containing one."""


class InvalidQuery(ValueError):
    """A query that the search cannot carry out as written."""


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


def _check_query(query: str) -> str:
    """Reject queries that would escape their parentheses and so widen the search."""
    text = " ".join(query.split())
    outside_quotes = re.sub(r'"[^"]*"', "", text)
    if '"' in outside_quotes:
        raise InvalidQuery("The query has an unmatched quotation mark")
    for opening, closing in ("()", "[]"):
        depth = 0
        for character in outside_quotes:
            depth += (character == opening) - (character == closing)
            if depth < 0:
                break
        if depth != 0:
            raise InvalidQuery(f"The query has an unmatched {opening} or {closing}")
    if not any(character.isalnum() for character in text):
        raise InvalidQuery("The query has no words")
    return text


def _is_search_answer(answer: object) -> bool:
    try:
        found = answer["esearchresult"]
        int(found["count"])
        return "ERROR" not in found and all(str(n).isdecimal() for n in found["idlist"])
    except (KeyError, TypeError, ValueError):
        return False


class PmcSource:
    """Open-access papers in PMC, or with the name "pnas" only those from PNAS."""

    def __init__(self, http: HttpClient, name: str = "pmc"):
        if name not in SOURCES:
            raise ValueError(f"Unknown source: {name}")
        self.name = name
        self._http = http

    def search(self, criteria: Criteria) -> SearchResult:
        """Return up to `criteria.limit` PMCIDs, most relevant first."""
        term = f"({_check_query(criteria.query)}) AND open access[filter]{SOURCES[self.name]}"
        if criteria.date_from or criteria.date_to:
            first = last = None
            if criteria.date_from:
                first = date_bounds(criteria.date_from)[0].strftime("%Y/%m/%d")
            if criteria.date_to:
                last = date_bounds(criteria.date_to)[1].strftime("%Y/%m/%d")
            term += f" AND {first or '1800'}:{last or '3000'}[pdat]"

        identifiers: dict[str, None] = {}
        start = 0
        while True:
            size = min(PAGE_SIZE, criteria.limit - start)
            found = self._search_page(term, start, size)
            total = int(found["count"])
            if start == 0:
                notes = self._check_warnings(found, total)
            identifiers |= dict.fromkeys(f"PMC{n}" for n in found["idlist"])
            start += size
            if not found["idlist"] or start >= min(criteria.limit, total):
                return SearchResult(tuple(identifiers), total, notes)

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

    def _search_page(self, term: str, start: int, size: int) -> dict:
        query = {
            "db": "pmc",
            "retmode": "json",
            "sort": "relevance",
            "retstart": str(start),
            "retmax": str(size),
            "term": term,
        }
        return self._get(_SEARCH, query, usable=_is_search_answer).json()["esearchresult"]

    @staticmethod
    def _check_warnings(found: dict, total: int) -> tuple[str, ...]:
        """PMC drops words it does not know, which can turn a narrow search into a broad one."""
        errors, warnings = found.get("errorlist") or {}, found.get("warninglist") or {}
        unknown = [
            *errors.get("phrasesnotfound", []),
            *errors.get("fieldsnotfound", []),
            *warnings.get("quotedphrasesnotfound", []),
        ]
        # An error list that names nothing is the only trace of an unknown [tag].
        if total and not unknown and "errorlist" in found:
            raise InvalidQuery(
                "PMC did not understand part of the query. Check any [tag], such as [title]."
            )
        notes = []
        if unknown:
            message = f"PMC does not know: {', '.join(unknown)}"
            if total:
                raise InvalidQuery(f"{message}. It would search without this, so nothing was run.")
            notes.append(message)
        ignored = [
            *warnings.get("phrasesignored", []),
            *(m for m in warnings.get("outputmessages", []) if m != "No items found."),
        ]
        if ignored:
            notes.append(f"PMC ignored: {', '.join(ignored)}")
        return tuple(notes)

    def _find_doi(self, doi: str) -> list[str]:
        found = self._search_page(f'"{doi}"[doi]', 0, 5)
        return [f"PMC{n}" for n in found["idlist"]]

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
                source_names=(self.name,),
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
