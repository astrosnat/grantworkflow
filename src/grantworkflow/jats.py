"""Turn a JATS XML article into a Paper."""

import re
from collections import Counter

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from grantworkflow.models import Location, Paper, Paragraph, TaggedFunding

# Content held apart from the paragraph around it, or not readable as prose.
_BLOCKS = {"fig", "fig-group", "table-wrap", "table-wrap-group", "boxed-text"}
_SKIPPED = _BLOCKS | {"tex-math", "ref-list", "supplementary-material"}
_NOTICE = re.compile(r"correct|retract|concern|erratum", re.IGNORECASE)
_HREF = "{http://www.w3.org/1999/xlink}href"


class UnreadableArticle(ValueError):
    """The file is not a usable article."""


def parse_article(
    xml: bytes,
    *,
    pmcid: str,
    version: int,
    source_url: str,
    source_names: tuple[str, ...] = (),
    doi: str | None = None,
    pmid: str | None = None,
    licence: str | None = None,
    retracted: bool = False,
) -> Paper:
    try:
        root = ET.fromstring(xml)
    except (ET.ParseError, DefusedXmlException) as error:
        raise UnreadableArticle(f"The article file could not be read ({type(error).__name__})") from None
    article = root if root.tag == "article" else root.find(".//article")
    meta = article.find("front/article-meta") if article is not None else None
    if meta is None:
        raise UnreadableArticle("The article file could not be read (no article found)")

    body = article.find("body")
    return Paper(
        pmcid=pmcid,
        version=version,
        source_url=source_url,
        source_names=source_names,
        title=_text(meta.find("title-group/article-title")) or None,
        authors=tuple(_authors(meta)),
        affiliations=tuple(filter(None, (_text(a, {"label", "sup"}) for a in meta.iter("aff")))),
        doi=doi or _text(meta.find("article-id[@pub-id-type='doi']")) or None,
        pmid=pmid,
        published=_published(meta),
        licence=licence,
        retracted=retracted or article.get("article-type") == "retraction",
        notices=tuple(_notices(meta)),
        paragraphs=tuple(_paragraphs(article, meta)),
        funding=tuple(_funding(meta)),
        has_body=body is not None and body.find(".//p") is not None,
    )


def _text(element, skip=frozenset()) -> str:
    """All text inside an element, with spacing tidied."""
    if element is None:
        return ""
    parts = []

    def collect(node):
        parts.append(node.text or "")
        for child in node:
            if child.tag not in skip:
                # Without a mark, 10 to the power 5 would read as 105.
                if child.tag == "sup" and parts and re.search(r"\d$", "".join(parts[-2:])):
                    if child.find(".//xref") is None:
                        parts.append("^")
                collect(child)
            parts.append(child.tail or "")

    collect(element)
    return " ".join("".join(parts).split())


def _authors(meta):
    for contributor in meta.findall("contrib-group/contrib"):
        if contributor.get("contrib-type", "author") != "author":
            continue
        name = contributor.find(".//name")
        if name is not None:
            given, surname = _text(name.find("given-names")), _text(name.find("surname"))
            yield f"{given} {surname}".strip()
        elif contributor.find("collab") is not None:
            yield _text(contributor.find("collab"), {"contrib-group"})


def _published(meta) -> str | None:
    """The earliest publication date, as precisely as it is stated."""
    dates = []
    for element in meta.findall("pub-date"):
        if "release" in (element.get("pub-type") or element.get("date-type") or ""):
            continue
        try:
            parts = [int(_text(element.find(name))) for name in ("year", "month", "day")
                     if element.find(name) is not None]
        except ValueError:
            continue
        if parts and element.find("year") is not None:
            # A date without a month cannot be placed before one in the same year.
            dates.append((parts + [99, 99])[:3] + [parts])
    if not dates:
        return None
    year, *rest = min(dates)[3]
    return "-".join([f"{year:04}", *(f"{part:02}" for part in rest)])


def _notices(meta):
    for related in meta.findall("related-article"):
        kind = related.get("related-article-type", "")
        if _NOTICE.search(kind):
            yield f"{kind.replace('-', ' ')}: {related.get(_HREF) or _text(related) or 'not stated'}"


def _funding(meta):
    for group in meta.findall("funding-group/award-group"):
        source = group.find("funding-source")
        institution = source.find(".//institution") if source is not None else None
        named = institution if institution is not None else source
        funder = _text(named, {"named-content", "institution-id"}) or None
        numbers = [_text(n) for n in group.findall("award-id")] or [None]
        for number in numbers:
            yield TaggedFunding(funder, number or None)


def _paragraphs(article, meta):
    counts = Counter()

    def make(text, path):
        if text:
            section = " / ".join(path)
            counts[section] += 1
            yield Paragraph(Location(section, counts[section]), text)

    def walk(element, path):
        for child in element:
            if child.tag == "p":
                yield from make(_text(child, _SKIPPED), path)
                for block in child:
                    if block.tag in _BLOCKS:
                        yield from walk_block(block, path)
            elif child.tag == "sec":
                title = _text(child.find("title")).rstrip(".")
                # "Main text" names only paragraphs outside any section.
                outer = [] if path == ["Main text"] and title else path
                yield from walk(child, [*outer, title] if title else outer)
            elif child.tag in _BLOCKS:
                yield from walk_block(child, path)
            elif child.tag not in _SKIPPED:
                yield from walk(child, path)

    def walk_block(block, path):
        label = _text(block.find("label")).rstrip(".")
        path = [*path, label] if label else path
        if block.tag != "table-wrap":
            yield from walk(block, path)
            return
        caption = block.find("caption")
        if caption is not None:
            yield from make(_text(caption.find("title")), path)
            yield from walk(caption, path)
        for row in block.iter("tr"):
            yield from make(" | ".join(_text(cell) for cell in row), path)
        foot = block.find("table-wrap-foot")
        if foot is not None:
            yield from walk(foot, path)

    for abstract in meta.findall("abstract"):
        yield from walk(abstract, [_text(abstract.find("title")).rstrip(".") or "Abstract"])
    if article.find("body") is not None:
        yield from walk(article.find("body"), ["Main text"] if article.find("body/p") is not None else [])
    for statement in meta.findall("funding-group/funding-statement"):
        yield from make(_text(statement), ["Funding statement"])
    if meta.find("author-notes") is not None:
        yield from walk(meta.find("author-notes"), ["Footnotes"])
    for element in article.findall("back/*"):
        if element.tag == "ack":
            yield from walk(element, [_text(element.find("title")).rstrip(".") or "Acknowledgments"])
        elif element.tag == "fn-group":
            yield from walk(element, ["Footnotes"])
        elif element.tag in ("sec", "notes"):
            title = _text(element.find("title")).rstrip(".")
            yield from walk(element, [title or "Notes"])
