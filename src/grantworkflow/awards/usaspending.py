"""DoD, DoE, NASA and USDA awards from USAspending, which holds records the agencies submit."""

import re
from urllib.parse import quote

from grantworkflow.awards.base import ask, iso_date, unreadable
from grantworkflow.http import HttpClient
from grantworkflow.models import Agency, Award, CouldNotCheck

NAME = "USAspending"
_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
_AGENCIES = {
    "Department of Defense": Agency.DOD,
    "Department of Energy": Agency.DOE,
    "National Aeronautics and Space Administration": Agency.NASA,
    "Department of Agriculture": Agency.USDA,
    "National Science Foundation": Agency.NSF,
}
# Grants and contracts cannot be requested together.
_AWARD_TYPES = (["02", "03", "04", "05"], ["A", "B", "C", "D"])
_FIELDS = ["Award ID", "Recipient Name", "Start Date", "End Date", "Awarding Agency", "Description"]

# Search covers activity from October 2007, the start of fiscal year 2008.
_FIRST_YEAR = 2008
_YEAR_IN_NUMBER = [
    re.compile(p)
    for p in (
        r"(?:W\w{5}|N\d{5}|FA\d{4}|HR\d{4}|HDTRA1|HT\d{4}|H98230)(\d{2})",
        r"DE(?:AC|AI|AM|FC|FG|GM)\d{2}(\d{2})",
        r"80[A-Z]{2}[A-Z0-9]{2}(\d{2})",
        r"NN[A-Z](\d{2})",
        r"((?:19|20)\d{2})\d{10}$",
    )
]


class UsaSpending:
    name = NAME
    agencies = frozenset({Agency.DOD, Agency.DOE, Agency.NASA, Agency.USDA})

    def __init__(self, http: HttpClient):
        self._http = http

    def lookup(self, agency: Agency, number: str) -> list[Award]:
        awards = []
        for codes in _AWARD_TYPES:
            query = {
                "filters": {"award_type_codes": codes, "award_ids": [number]},
                "fields": _FIELDS,
                "limit": 100,
                "page": 1,
            }
            response = ask(NAME, self._http.post_json, _URL, query)
            try:
                for record in response.json()["results"]:
                    same = re.sub(r"\W", "", record["Award ID"]).upper() == number
                    owner = _AGENCIES.get(record["Awarding Agency"])
                    if same and owner:
                        awards.append(self._award(record, owner, response.retrieved_at))
            except (AttributeError, KeyError, TypeError, ValueError):
                raise unreadable(NAME) from None
        if not awards and _award_year(number) < _FIRST_YEAR:
            raise CouldNotCheck(
                f"{NAME} has no such award, but its search covers only activity since October 2007"
            )
        return awards

    @staticmethod
    def _award(record: dict, owner: Agency, retrieved_at) -> Award:
        record_id = quote(record["generated_internal_id"], safe="")
        return Award(
            award_number=record["Award ID"],
            agency=owner,
            record_source=NAME,
            record_url=f"https://www.usaspending.gov/award/{record_id}",
            retrieved_at=retrieved_at,
            title=record.get("Description"),
            recipient=record.get("Recipient Name"),
            start=iso_date(record.get("Start Date")),
            end=iso_date(record.get("End Date")),
        )


def _award_year(number: str) -> int:
    """The year in an award number, or a recent year when the form is recent and has none."""
    if re.match(r"NA[GS]\d", number):
        return 0  # NASA stopped using these forms before the search period
    for pattern in _YEAR_IN_NUMBER:
        if match := pattern.match(number):
            year = int(match[1])
            return year if year > 99 else year + (1900 if year > 50 else 2000)
    return _FIRST_YEAR
