"""Find grant references in a paper and put their numbers in lookup form.

The form of a number outweighs the funder named beside it, because publishers sometimes tag the
wrong funder. Forms that could be something else count only when the right funder is named nearby.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

from grantworkflow.models import FUNDING_METADATA, Agency, GrantReference, Mention, Paper

_FUNDING_SECTION = re.compile(r"acknowledg|funding|financial support|footnotes", re.IGNORECASE)
# Written by publishers in the number field when there is no number.
_NO_NUMBER = re.compile(r"none|nil|n\.?/?a\.?|not applicable|-+", re.IGNORECASE)
# Often nested inside the acknowledgments, and full of patent numbers.
_NOT_FUNDING_SECTION = re.compile(r"competing|conflict|contributions|disclosure", re.IGNORECASE)

# --- Funder names --------------------------------------------------------------

_NAMES = {
    Agency.NIH: r"National Institutes? of Health|NIH"
    r"|National (?:Cancer Institute|Eye Institute|Library of Medicine"
    r"|Human Genome Research Institute|Heart, Lung,? and Blood Institute"
    r"|Center for Advancing Translational Sciences"
    r"|Institute (?:of|on|for) (?:General Medical|Allergy|Mental Health|Neurological|Diabetes"
    r"|Aging|Child Health|Environmental Health|Drug Abuse|Alcohol|Biomedical Imaging|Deafness"
    r"|Dental|Arthritis|Nursing|Minority))"
    r"|NIGMS|NCI|NIAID|NIMH|NINDS|NHLBI|NIDDK|NIA|NICHD|NEI|NIEHS|NIDA|NIAAA|NHGRI|NIBIB|NIDCD"
    r"|NIDCR|NIAMS|NCATS|NLM|NINR|NIMHD|NCCIH",
    Agency.NSF: r"National Science Foundation|NSF",
    Agency.DOD: r"Department of Defense|DoD|DOD|Army Research (?:Office|Laborator(?:y|ies))|ARO|ARL"
    r"|Office of Naval Research|ONR|Naval Research Laboratory"
    r"|Air Force (?:Office of Scientific Research|Research Laboratory)|AFOSR|AFRL"
    r"|Defense (?:Advanced Research Projects|Threat Reduction) Agency|DARPA|DTRA"
    r"|Congressionally Directed Medical Research Programs?|CDMRP",
    Agency.DOE: r"Department of Energy|DOE|DoE|ARPA-E|National Nuclear Security Administration|NNSA",
    Agency.NASA: r"National Aeronautics and Space Administration|NASA",
    Agency.USDA: r"Department of Agriculture|USDA|National Institute of Food and Agriculture|NIFA"
    r"|Agricultural Research Service|Agriculture and Food Research Initiative|AFRI",
}
_SUPPORTED = re.compile(
    r"\b(?:" + "|".join(f"(?P<{agency.name}>{names})" for agency, names in _NAMES.items()) + r")\b"
)
# "Swiss National Science Foundation" and "National Science Foundation of China" are not the NSF.
_FOREIGN_BEFORE = re.compile(
    r"\b(?:Swiss|Chinese|China|Korean?|Czech|Slovak|Irish|Austrian|Danish|Bulgarian|Croatian"
    r"|Georgian|Estonian|Romanian|Hungarian|Israeli?|Iranian?|UK|Natural)\s+$"
)
_FOREIGN_AFTER = re.compile(r"\s*(?:\([^)]*\)\s*)?of\s+(?:the\s+)?(?!Health)[A-Z]\w+")
_WORD = r"[A-Z][\w&'’.-]*"
_OTHER = re.compile(
    rf"\b(?:{_WORD}\s+(?:(?:of|for|and|de|&)\s+)?){{1,8}}"
    r"(?:Foundation|Fund|Trust|Council|Society|Association|Commission|Medical Institute)\b"
    r"(?:\s+of\s+[A-Z]\w+)?"
    rf"|\bMinistry of {_WORD}(?:(?:\s+and|,)?\s+{_WORD})*"
    r"|\bWellcome\b|\bDeutsche Forschungsgemeinschaft\b|\bDFG\b|\bNSFC\b|\bSNSF\b|\bHHMI\b|\bERC\b"
)


@dataclass(frozen=True)
class _Funder:
    start: int
    end: int
    name: str
    agency: Agency | None


def _funders(text: str) -> list[_Funder]:
    found = []
    masked = text
    for match in _SUPPORTED.finditer(text):
        start, end = match.span()
        agency = Agency[match.lastgroup]
        if agency in (Agency.NSF, Agency.NIH):
            before = _FOREIGN_BEFORE.search(text[:start])
            after = _FOREIGN_AFTER.match(text, end)
            if before or after:
                agency = None
                start = before.start() if before else start
                end = after.end() if after else end
        found.append(_Funder(start, end, text[start:end], agency))
        masked = masked[:start] + "\0" * (end - start) + masked[end:]
    found += [_Funder(*m.span(), m.group(), None) for m in _OTHER.finditer(masked)]
    return sorted(found, key=lambda f: f.start)


_SENTENCE_END = re.compile(r"(?:[a-z)]{2}|\d)(?<!\b[Nn]o)(?<!\b[Nn]os)\.\s+[A-Z][A-Za-z.]*\s")
_FROM = re.compile(
    r"[\s)]*(?:(?:,|and|&)\s*#?[\w–-]*\d[\w–-]*[\s)]*)*(?:from|awarded by)\s+(?:the\s+)?(?:U\.?S\.?A?\.?\s+)?"
)


def _funder_near(text: str, start: int, end: int, funders: list[_Funder]) -> _Funder | None:
    """The funder a number belongs to: "... from X" just after it, else the last one before it."""
    link = _FROM.match(text, end)
    if link:
        for funder in funders:
            if funder.start == link.end():
                return funder
    before = [
        f
        for f in funders
        if f.end <= end and start - f.end < 400 and not _SENTENCE_END.search(text, f.end, start)
    ]
    if before:
        return before[-1]
    return next((f for f in funders if 0 <= f.start - end < 200), None)


# --- Number forms --------------------------------------------------------------

_S = r"[\s–—‐‑/-]*"
_START = r"(?<![A-Za-z0-9])"
_ACTIVITY = r"(?:[A-Z]\d{2}|[A-Z]{2}\d|[A-Z]\d[A-Z]|ZI[ACD])"
_INSTITUTE = (
    r"(?:AA|AG|AI|AR|AT|CA|DA|DC|DE|DK|EB|ES|EY|GM|HD|HG|HL|LM|MD|MH|NR|NS|OD|RR|TR|TW)"
)
_NIH_SUFFIX = r"(?:[-–]\d{2}(?:A\d)?(?:S\d)?|[-–]?S\d)?"
_NSF_DIVISION = (
    r"(?:ACI|AGS|ANT|ARC|AST|ATM|BCS|CBET|CCF|CHE|CMMI|CNS|DBI|DEB|DGE|DMR|DMS|DRL|DUE|EAR|ECCS"
    r"|EEC|EF|EFMA|EFRI|HRD|IIP|IIS|IOS|MCB|NNCI|OAC|OCE|OIA|OISE|OPP|PHY|PLR|RISE|SES|SMA|SBE)"
)


def _compact(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _nih(match) -> str:
    activity = match.groupdict().get("activity") or ""
    return f"{activity}{match['institute']}{match['serial']:0>6}"


def _nsf(match) -> str | None:
    digits = _compact(match["number"])
    # NSF numbers begin with the fiscal year, so 28 to 59 cannot be one.
    return None if 28 <= int(digits[:2]) <= 59 else digits


def _whole(match) -> str:
    return _compact(match["number"])


def _partial(match) -> None:
    return None


@dataclass(frozen=True)
class _Form:
    agency: Agency
    pattern: re.Pattern
    normalize: object
    needs_funder: bool = False
    partial: bool = False


def _form(agency, pattern, normalize=_whole, **options):
    return _Form(agency, re.compile(_START + pattern), normalize, **options)


# Tried in order. Text claimed by one form is not offered to the next.
_FORMS = [
    _form(Agency.DOE, rf"(?P<number>DE{_S}(?:(?:SC|NA|AR|EE|FE|NE|OE|EM|CR|CE){_S}\d{{7}}"
          rf"|(?:AC|AI|AM|FC|FG|GM)\d{{2}}{_S}\d{{2}}[A-Z]{{2}}\d{{4,5}}))(?!\w)"),
    _form(Agency.DOD, rf"(?P<number>(?:W\d{{3}}[A-Z0-9]{{2}}|W\d{{2}}[A-Z]{{3}}|N\d{{5}}|FA\d{{4}}"
          rf"|HR\d{{4}}|HDTRA1|HT\d{{4}}|H98230){_S}\d{{2}}{_S}[A-Z0-9]{_S}\d{{4}})(?!\w)"),
    _form(Agency.NASA, rf"(?P<number>80[A-Z]{{2}}[A-Z0-9]{{2}}{_S}\d{{2}}{_S}[A-Z0-9]{_S}[A-Z0-9]\d{{3}}"
          rf"|NN[A-Z]{_S}\d{{2}}{_S}[A-Z]{{2}}\d{{2,4}}[A-Z]"
          r"|NAG\d{0,2}[-–]\d{3,5}|NAS\d{1,2}[-–]\d{4,6})(?!\w)"),
    _form(Agency.USDA, r"(?<![-–])(?P<number>(?:19|20)\d{2}[-–]\d{5}[-–]\d{5})(?![\w])"),
    _form(Agency.USDA, r"(?P<number>20\d{12}|58[-–]\d{4}[-–]\d[-–]\d{3})(?!\w)", needs_funder=True),
    _form(Agency.NIH, rf"(?:\d{_S})?(?P<activity>{_ACTIVITY}){_S}(?P<institute>{_INSTITUTE}){_S}"
          rf"(?P<serial>\d{{5,6}})(?!\d){_NIH_SUFFIX}", _nih),
    _form(Agency.NIH, rf"(?:\d\s?)?{_ACTIVITY}{_S}{_INSTITUTE}(?:{_S}\d{{1,4}})?(?!\w)",
          _partial, partial=True),
    # A postcode such as "Los Angeles, CA 90095" has the same shape, as do some cell lines.
    _form(Agency.NIH, rf"(?<![a-z],\s)(?P<institute>{_INSTITUTE})[\s–-]*(?P<serial>\d{{5,6}})(?!\d)"
          rf"{_NIH_SUFFIX}(?!\w)(?!\s+cells?\b)", _nih, needs_funder=True),
    _form(Agency.NSF, rf"{_NSF_DIVISION}{_S}(?P<number>\d{{2}}-?\d{{5}})(?!\w)", _nsf),
    _form(Agency.NSF, r"(?<![.–-])(?:(?!NSF)[A-Z]{2,5}[\s–-]*)?(?P<number>\d{2}-?\d{5})(?![\w–-])",
          _nsf, needs_funder=True),
]

# Any other number introduced as a grant, for partial numbers and funders not covered above.
_OTHER_NUMBER = re.compile(
    r"(?<![\w./@–-])#?(?P<number>(?:(?!ID|NO)[A-Z]{2,5}\s)?[A-Z0-9][A-Za-z0-9]*(?:[-–/_.][A-Za-z0-9]+)*)(?!\w)"
)
_INTRODUCED = re.compile(
    r"(?:\b(?:grants?|awards?|contracts?|fellowships?|agreements?|projects?|numbers?|nos?\.?|ID)"
    r"\s*[:(#]?\s*|(?<!\w)\()$",  # not "t(190)"
    re.IGNORECASE,
)
_LIST_GAP = re.compile(r"[\s,;]*(?:and|or|&)?\s*")
_YEARS = re.compile(r"(?:19|20)\d{2}(?:[-–/](?:(?:19|20)?\d{2}))?")


@dataclass(frozen=True)
class _Found:
    start: int
    end: int
    printed: str
    agency: Agency | None
    normalized: str | None
    funder: str | None


def _scan(text: str, tagged_funder: _Funder | None = None) -> list[_Found]:
    """Every grant number in a piece of text. A tagged funder applies to all of it."""
    funders = [] if tagged_funder else _funders(text)
    found: list[_Found] = []

    def free(start, end):
        return all(end <= f.start or start >= f.end for f in found)

    def near(start, end):
        return tagged_funder or _funder_near(text, start, end, funders)

    for form in _FORMS:
        for match in form.pattern.finditer(text):
            start, end = match.span()
            if not free(start, end):
                continue
            funder = near(start, end)
            if form.needs_funder and (funder is None or funder.agency is not form.agency):
                continue
            normalized = form.normalize(match)
            if normalized is None and not form.partial:
                continue
            name = funder.name if funder else None
            found.append(_Found(start, end, match.group(), form.agency, normalized, name))

    if tagged_funder is None:
        for match in _OTHER_NUMBER.finditer(text):
            start, end = match.span()
            printed = match["number"]
            if (
                sum(c.isdigit() for c in printed) < 3
                or _YEARS.fullmatch(printed)
                or not free(start, end)
            ):
                continue
            follows = any(f.end < start and _LIST_GAP.fullmatch(text, f.end, start) for f in found)
            if not follows and not _INTRODUCED.search(text[:start]):
                continue
            funder = near(start, end)
            agency, name = (funder.agency, funder.name) if funder else (None, None)
            found.append(_Found(start, end, printed, agency, None, name))
    return sorted(found, key=lambda f: f.start)


def _scan_tag(funder_name: str | None, number: str) -> Iterator[_Found]:
    named = _funders(funder_name) if funder_name else []
    agency = named[0].agency if named else None
    funder = _Funder(0, 0, funder_name or "", agency)
    parts = [p for p in re.split(r"\s*(?:[,;&]|\band\b)\s*", number) if p]
    for part in parts:
        matches = _scan(part, funder)
        if matches:
            yield from (replace(m, funder=funder_name) for m in matches)
        elif len(parts) == 1 or any(c.isdigit() for c in part):
            yield _Found(0, 0, part, agency, None, funder_name)


def find_references(paper: Paper) -> tuple[GrantReference, ...]:
    found: list[tuple[_Found, Mention]] = []
    for tag in paper.funding:
        if tag.number and not _NO_NUMBER.fullmatch(tag.number.strip()):
            for item in _scan_tag(tag.funder, tag.number):
                found.append((item, Mention(item.printed, FUNDING_METADATA)))
    for paragraph in paper.paragraphs:
        section = paragraph.location.section
        if _FUNDING_SECTION.search(section) and not _NOT_FUNDING_SECTION.search(section):
            for item in _scan(paragraph.text):
                found.append((item, Mention(item.printed, paragraph.location)))

    # "GM 79465" and "R01 GM079465" are the same award when only one full form is present.
    full = {i.normalized for i, _ in found if i.agency is Agency.NIH and i.normalized}
    merged: dict[object, GrantReference] = {}
    for item, mention in found:
        normalized = item.normalized
        if item.agency is Agency.NIH and normalized and len(normalized) == 8:
            longer = [n for n in full if len(n) > 8 and n.endswith(normalized)]
            normalized = longer[0] if len(longer) == 1 else normalized
        key = (item.agency, normalized) if normalized else _compact(item.printed) or item.printed
        existing = merged.get(key)
        if existing is None:
            merged[key] = GrantReference((mention,), item.funder, item.agency, normalized)
        elif mention not in existing.mentions:
            merged[key] = replace(existing, mentions=(*existing.mentions, mention))
    return _merge_truncated(list(merged.values()))


def _merge_truncated(references: list[GrantReference]) -> tuple[GrantReference, ...]:
    """Join a number that lost a character or two at either end to its complete form."""
    kept = list(references)
    for short in references:
        text = _compact(short.printed)
        if short.normalized or len(text) < 8:
            continue
        for i, full in enumerate(kept):
            whole = full.normalized or _compact(full.printed)
            if full is not short and 0 < len(whole) - len(text) <= 2 and (
                whole.startswith(text) or whole.endswith(text)
            ):
                kept[i] = replace(full, mentions=(*full.mentions, *short.mentions))
                kept = [r for r in kept if r is not short]
                break
    return tuple(kept)
