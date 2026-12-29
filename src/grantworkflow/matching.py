"""Decide the status of a grant reference. Rules are in data-model.md."""

import re
import unicodedata
from calendar import monthrange
from collections.abc import Iterable
from datetime import date

from grantworkflow.awards.base import AwardSource
from grantworkflow.models import Award, AwardStatus, CouldNotCheck, GrantReference, Paper

YEARS_AFTER_END = 5


def resolve(
    reference: GrantReference, paper: Paper, sources: Iterable[AwardSource]
) -> GrantReference:
    agency = reference.agency
    if agency is None and reference.funder_printed:
        return reference.with_result(
            AwardStatus.NOT_SUPPORTED, f"{reference.funder_printed} is not a supported agency"
        )
    if agency is None:
        return reference.with_result(
            AwardStatus.AMBIGUOUS, "The paper does not make clear which agency made this award"
        )
    if reference.normalized is None:
        return reference.with_result(
            AwardStatus.AMBIGUOUS, f"The number is incomplete or not in a known {agency} form"
        )
    source = next((s for s in sources if agency in s.agencies), None)
    if source is None:
        return reference.with_result(AwardStatus.COULD_NOT_CHECK, f"No source covers {agency}")
    try:
        awards = tuple(source.lookup(agency, reference.normalized))
    except CouldNotCheck as error:
        return reference.with_result(AwardStatus.COULD_NOT_CHECK, error.reason)

    if not awards:
        return reference.with_result(AwardStatus.NOT_FOUND, f"{source.name} has no award with this number")
    if len(awards) > 1:
        return reference.with_result(
            AwardStatus.AMBIGUOUS, f"{len(awards)} different awards match this number", awards
        )
    problems, notes = _check_fit(reference, paper, awards[0])
    if problems:
        return reference.with_result(AwardStatus.AMBIGUOUS, "; ".join(problems), awards)
    return reference.with_result(AwardStatus.VERIFIED, "; ".join(notes) or None, awards)


def _check_fit(reference: GrantReference, paper: Paper, award: Award):
    """Reasons to doubt the match, and checks that could not be made."""
    problems, notes = [], []
    if not award.official:
        problems.append(f"{award.record_source} is not an official source")
    if award.agency is not reference.agency:
        problems.append(f"The record belongs to {award.agency}, not {reference.agency}")

    if paper.published is None:
        notes.append("The publication date is not stated, so dates were not compared")
    else:
        earliest, latest = _date_range(paper.published)
        if award.start is None or award.end is None:
            notes.append("The record lacks a start or end date, so dates were only partly compared")
        if award.start and latest < award.start:
            problems.append(f"The paper was published before the award began ({award.start})")
        if award.end and earliest > _years_later(award.end, YEARS_AFTER_END):
            problems.append(
                f"The paper was published more than {YEARS_AFTER_END} years after the award "
                f"ended ({award.end})"
            )

    people = [n for n in award.investigators if n.strip()]
    can_compare_people = bool(people and paper.authors)
    can_compare_places = bool(award.recipient and paper.affiliations)
    if not can_compare_people and not can_compare_places:
        problems.append("Neither the investigator nor the recipient could be compared with the paper")
    elif not (
        (can_compare_people and any(_same_person(p, a) for p in people for a in paper.authors))
        or (
            can_compare_places
            and any(_same_place(award.recipient, a) for a in paper.affiliations)
        )
    ):
        listed = ", ".join(people[:3]) or "not listed"
        problems.append(
            "No author or affiliation could be matched to the award "
            f"(investigators: {listed}; recipient: {award.recipient or 'not listed'})"
        )
    return problems, notes


# --- Dates ---


def _date_range(published: str) -> tuple[date, date]:
    """The first and last days a partial date could mean."""
    year, month, day = ([int(p) for p in published.split("-")] + [None, None])[:3]
    first = date(year, month or 1, day or 1)
    last_month = month or 12
    return first, date(year, last_month, day or monthrange(year, last_month)[1])


def _years_later(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


# --- Names ---


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", _plain(text).replace("'", "").replace("’", ""))


def _same_person(investigator: str, author: str) -> bool:
    """Compare "SURNAME, GIVEN" or "Given Surname" with "Given Surname"."""
    suffixes = {"jr", "sr", "ii", "iii", "iv"}
    author_words = [w for w in _words(author) if w not in suffixes]
    if "," in investigator:
        surname, given = investigator.split(",", 1)
        surname_words, given_words = _words(surname), _words(given)
    else:
        words = [w for w in _words(investigator) if w not in suffixes]
        surname_words, given_words = words[-1:], words[:-1]
    if not surname_words or not given_words or len(author_words) <= len(surname_words):
        return False
    if author_words[-len(surname_words) :] != surname_words:
        return False
    a, b = given_words[0], author_words[0]
    return a.startswith(b) or b.startswith(a)


_FILLER = {"the", "of", "and", "at", "in", "for", "a"}
_LEGAL = {
    "board", "regents", "trustees", "rector", "visitors", "president", "fellows",
    "inc", "incorporated", "llc", "corp", "corporation", "system",
}  # fmt: skip
_SHORT = {"univ": "university", "inst": "institute", "coll": "college"}
# Legal names that differ from the name used in affiliations.
_KNOWN_AS = {
    "georgia tech research": "georgia institute technology",
    "leland stanford junior university": "stanford university",
    "rutgers state university": "rutgers",
    "rutgers state university new jersey": "rutgers",
}
_GENERIC = {"university", "institute", "college", "state", "national", "technology", "research"}


def _place_words(text: str) -> list[str]:
    words = [_SHORT.get(w, w) for w in _words(text)]
    return [w for w in words if w not in _FILLER]


def _same_place(recipient: str, affiliation: str) -> bool:
    """Whether a part of the affiliation begins with the recipient's name."""
    wanted = [w for w in _place_words(recipient) if w not in _LEGAL]
    wanted = _KNOWN_AS.get(" ".join(wanted), " ".join(wanted)).split()
    if not set(wanted) - _GENERIC:
        return False
    parts = [_place_words(part) for part in re.split(r"[,;]", affiliation)]
    for i, part in enumerate(parts):
        # A longer name may run past a comma: "University of California, Berkeley".
        joined = part + (parts[i + 1] if len(wanted) >= 3 and i + 1 < len(parts) else [])
        if joined[: len(wanted)] == wanted:
            return True
    return False
