"""NIH awards from RePORTER. NIH asks for at most one request per second."""

from grantworkflow.awards.base import ask, iso_date, unreadable
from grantworkflow.http import HttpClient
from grantworkflow.models import Agency, Award

NAME = "NIH RePORTER"
_URL = "https://api.reporter.nih.gov/v2/projects/search"
_PAGE = 500
_FIELDS = [
    "CoreProjectNum",
    "SubprojectId",
    "FiscalYear",
    "ProjectTitle",
    "Organization",
    "ContactPiName",
    "PrincipalInvestigators",
    "ProjectStartDate",
    "ProjectEndDate",
    "ProjectDetailUrl",
]


class NihReporter:
    name = NAME
    agencies = frozenset({Agency.NIH})

    def __init__(self, http: HttpClient):
        self._http = http

    def lookup(self, agency: Agency, number: str) -> list[Award]:
        records, retrieved_at = self._records(number)
        try:
            projects: dict[str, list[dict]] = {}
            for record in records:
                core = record["core_project_num"]
                # The number may lack its activity code, as in "GM079465".
                if core == number or (len(number) == 8 and core.endswith(number)):
                    projects.setdefault(core, []).append(record)
            return [self._award(core, years, retrieved_at) for core, years in projects.items()]
        except (AttributeError, KeyError, TypeError, ValueError):
            raise unreadable(NAME) from None

    def _records(self, number: str):
        records = []
        while True:
            query = {
                "criteria": {"project_nums": [number]},
                "include_fields": _FIELDS,
                "offset": len(records),
                "limit": _PAGE,
            }
            response = ask(NAME, self._http.post_json, _URL, query)
            try:
                data = response.json()
                page, total = data["results"], data["meta"]["total"]
                records += page
            except (KeyError, TypeError):
                raise unreadable(NAME) from None
            if len(records) >= total:
                return records, response.retrieved_at
            if not page:
                raise unreadable(NAME)

    @staticmethod
    def _award(core: str, records: list[dict], retrieved_at) -> Award:
        """Combine an award's yearly records. The newest main record describes it."""
        main = max(records, key=lambda r: (not r.get("subproject_id"), r["fiscal_year"]))
        names = {}
        for record in [main, *records]:
            people = [p["full_name"] for p in record.get("principal_investigators") or []]
            for name in people or [record.get("contact_pi_name") or ""]:
                if name.strip():
                    names[" ".join(name.split())] = None
        starts = [d for r in records if (d := iso_date(r.get("project_start_date")))]
        ends = [d for r in records if (d := iso_date(r.get("project_end_date")))]
        url = main["project_detail_url"]
        if not url.startswith("https://reporter.nih.gov/"):
            raise ValueError("unexpected record address")
        return Award(
            award_number=core,
            agency=Agency.NIH,
            record_source=NAME,
            record_url=url,
            retrieved_at=retrieved_at,
            title=main.get("project_title"),
            recipient=(main.get("organization") or {}).get("org_name"),
            investigators=tuple(names),
            start=min(starts, default=None),
            end=max(ends, default=None),
        )
