"""What every award source shares."""

from datetime import date
from typing import Protocol

from grantworkflow.http import FetchFailed, Response
from grantworkflow.models import Agency, Award, CouldNotCheck


class AwardSource(Protocol):
    name: str
    agencies: frozenset[Agency]

    def lookup(self, agency: Agency, number: str) -> list[Award]:
        """Distinct matching awards. An empty list means the source has no such award.

        Raises CouldNotCheck whenever the source gave no trustworthy answer.
        """


def ask(name: str, fetch, *args, **options) -> Response:
    """Make a request, turning any failure into CouldNotCheck."""
    try:
        return fetch(*args, expect_json=True, **options)
    except FetchFailed as error:
        raise CouldNotCheck(f"{name} could not be used: {error.reason}") from None


def unreadable(name: str) -> CouldNotCheck:
    return CouldNotCheck(f"{name} sent an answer in an unexpected form")


def iso_date(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None
