"""NSF awards from the NSF award search API."""

import re
from datetime import datetime

from grantworkflow.awards.base import ask, unreadable
from grantworkflow.http import HttpClient
from grantworkflow.models import Agency, Award

NAME = "NSF Awards"
_URL = "https://api.nsf.gov/services/v1/awards.json"


class NsfAwards:
    name = NAME
    agencies = frozenset({Agency.NSF})

    def __init__(self, http: HttpClient):
        self._http = http

    def lookup(self, agency: Agency, number: str) -> list[Award]:
        response = ask(NAME, self._http.get, _URL, {"id": number})
        try:
            records = response.json()["response"]["award"]
            return [self._award(r, response.retrieved_at) for r in records if r["id"] == number]
        except (AttributeError, KeyError, TypeError, ValueError):
            raise unreadable(NAME) from None

    @staticmethod
    def _award(record: dict, retrieved_at) -> Award:
        people = [record.get("pdPIName") or "", *(record.get("coPDPI") or [])]
        return Award(
            award_number=record["id"],
            agency=Agency.NSF,
            record_source=NAME,
            record_url=f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={record['id']}",
            retrieved_at=retrieved_at,
            title=record.get("title"),
            recipient=record.get("awardeeName"),
            investigators=tuple(filter(None, (_name_only(p) for p in people))),
            start=_us_date(record.get("startDate")),
            end=_us_date(record.get("expDate")),
        )


def _name_only(person: str) -> str:
    """Drop the email address and notes NSF adds: "Lee Doe (Former) lee@example.org"."""
    return " ".join(re.sub(r"\([^)]*\)|\S+@\S+", " ", person).split())


def _us_date(value: str | None):
    return datetime.strptime(value, "%m/%d/%Y").date() if value else None
