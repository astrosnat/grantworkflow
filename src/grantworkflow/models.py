"""Records shared by every stage. See specs/001-paper-qrp-audit/data-model.md."""

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from enum import StrEnum

# --- Errors raised by adapters -------------------------------------------------


class AdapterError(Exception):
    """Base for expected failures. The message is shown to the user as the reason."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class NotAvailable(AdapterError):
    """The paper is not in the open-access dataset."""


class SourceDown(AdapterError):
    """A paper source failed after retries."""


class CouldNotCheck(AdapterError):
    """An award lookup gave no trustworthy answer. This never means "not found"."""


class CouldNotAssess(AdapterError):
    """Screening could not be completed."""


# --- Fixed vocabularies --------------------------------------------------------


class Agency(StrEnum):
    NIH = "NIH"
    NSF = "NSF"
    DOD = "DoD"
    DOE = "DoE"
    NASA = "NASA"
    USDA = "USDA"


class AwardStatus(StrEnum):
    VERIFIED = "verified"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "not found"
    COULD_NOT_CHECK = "could not be checked"
    NOT_SUPPORTED = "agency not supported"


class Practice(StrEnum):
    P_HACKING = "p-hacking"
    HARKING = "HARKing"
    SELECTIVE_REPORTING = "selective reporting"
    OPTIONAL_STOPPING = "optional stopping"
    OUTCOME_SWITCHING = "outcome switching"
    SUSPICIOUS_ROUNDING = "suspicious rounding"
    CHERRY_PICKING = "cherry-picking"


class PracticeOutcome(StrEnum):
    INDICATOR_FOUND = "indicator found"
    NONE_IDENTIFIED = "none identified"
    COULD_NOT_ASSESS = "could not be assessed"
    NOT_APPLICABLE = "not applicable"


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ItemOutcome(StrEnum):
    PENDING = "pending"
    AUDITED = "audited"
    AUDITED_WITH_GAPS = "audited with gaps"
    NOT_RETRIEVED = "not retrieved"
    FAILED = "failed"


# --- Papers --------------------------------------------------------------------


@dataclass(frozen=True)
class Location:
    """A place in a paper. Tagged funding data has no paragraph number."""

    section: str
    paragraph: int | None = None

    def __str__(self) -> str:
        if self.paragraph is None:
            return self.section
        return f"{self.section}, paragraph {self.paragraph}"


FUNDING_METADATA = Location("funding metadata")


@dataclass(frozen=True)
class Paragraph:
    location: Location
    text: str


@dataclass(frozen=True)
class TaggedFunding:
    """Funding data the publisher tagged. Either part may be wrong or missing."""

    funder: str | None
    number: str | None


@dataclass(frozen=True)
class Paper:
    pmcid: str
    version: int
    title: str | None
    source_url: str
    authors: tuple[str, ...] = ()
    affiliations: tuple[str, ...] = ()
    doi: str | None = None
    pmid: str | None = None
    published: str | None = None  # YYYY, YYYY-MM or YYYY-MM-DD, as precise as stated
    source_names: tuple[str, ...] = ()
    licence: str | None = None
    retracted: bool = False
    notices: tuple[str, ...] = ()
    paragraphs: tuple[Paragraph, ...] = ()
    funding: tuple[TaggedFunding, ...] = ()
    has_body: bool = True


# --- Awards --------------------------------------------------------------------


@dataclass(frozen=True)
class Award:
    award_number: str
    agency: Agency
    record_source: str
    record_url: str
    retrieved_at: datetime
    official: bool = True
    title: str | None = None
    recipient: str | None = None
    investigators: tuple[str, ...] = ()
    start: date | None = None
    end: date | None = None


@dataclass(frozen=True)
class Mention:
    """One appearance of a grant reference, exactly as printed."""

    printed: str
    location: Location


@dataclass(frozen=True)
class GrantReference:
    """A grant reference and, once checked, its result.

    Duplicate references are merged, so each keeps every mention.
    """

    mentions: tuple[Mention, ...]
    funder_printed: str | None = None
    agency: Agency | None = None
    normalized: str | None = None
    status: AwardStatus | None = None  # None until checked
    status_reason: str | None = None
    awards: tuple[Award, ...] = ()

    def __post_init__(self):
        if not self.mentions:
            raise ValueError("A grant reference needs at least one mention")
        if self.status is AwardStatus.VERIFIED:
            if len(self.awards) != 1 or not self.awards[0].official:
                raise ValueError("A verified reference needs exactly one official award")
        elif self.status is not None and not self.status_reason:
            raise ValueError(f'Status "{self.status}" needs a reason')

    @property
    def printed(self) -> str:
        return self.mentions[0].printed

    def with_result(
        self, status: AwardStatus, reason: str | None = None, awards: tuple[Award, ...] = ()
    ) -> "GrantReference":
        return replace(self, status=status, status_reason=reason, awards=awards)


# --- Screening -----------------------------------------------------------------


@dataclass(frozen=True)
class QRPIndicator:
    practice: Practice
    quote: str
    location: Location
    reasoning: str
    severity: Severity


@dataclass(frozen=True)
class PracticeResult:
    practice: Practice
    outcome: PracticeOutcome
    explanation: str
    indicators: tuple[QRPIndicator, ...] = ()

    def __post_init__(self):
        if bool(self.indicators) != (self.outcome is PracticeOutcome.INDICATOR_FOUND):
            raise ValueError('Indicators must be present exactly when the result is "indicator found"')


@dataclass(frozen=True)
class RawScreening:
    """A screener's answer before its quotes have been checked against the paper."""

    results: list[dict]  # as in contracts/screening-output.schema.json
    skill_hash: str
    model: str
    screened_at: datetime


@dataclass(frozen=True)
class Screening:
    """A complete screening, or the reason there is none."""

    results: tuple[PracticeResult, ...] = ()
    skill_hash: str | None = None
    model: str | None = None
    screened_at: datetime | None = None
    discarded_quotes: int = 0
    not_assessed_reason: str | None = None

    def __post_init__(self):
        if self.not_assessed_reason is not None:
            if not self.not_assessed_reason or self.results:
                raise ValueError("An incomplete screening needs a reason and has no results")
            return
        if sorted(r.practice for r in self.results) != sorted(Practice):
            raise ValueError("A complete screening needs each practice exactly once")
        if not (self.skill_hash and self.model and self.screened_at):
            raise ValueError("A complete screening needs its skill hash, model and time")

    @property
    def complete(self) -> bool:
        return self.not_assessed_reason is None


# --- Runs ----------------------------------------------------------------------


@dataclass(frozen=True)
class Criteria:
    query: str
    sources: tuple[str, ...]
    limit: int
    date_from: str | None = None
    date_to: str | None = None


@dataclass
class RunItem:
    identifier: str
    title: str | None = None
    source_names: tuple[str, ...] = ()
    outcome: ItemOutcome = ItemOutcome.PENDING
    reason: str | None = None
    audit_file: str | None = None


@dataclass
class Run:
    """One execution. Saved as JSON after every paper so that it can be resumed."""

    run_id: str
    criteria: Criteria
    started_at: datetime
    items: list[RunItem] = field(default_factory=list)
    finished_at: datetime | None = None

    def pending(self) -> list[RunItem]:
        return [item for item in self.items if item.outcome is ItemOutcome.PENDING]

    def to_json(self) -> str:
        return json.dumps(asdict(self), default=datetime.isoformat, ensure_ascii=False, indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Run":
        data = json.loads(text)
        criteria = data["criteria"]
        finished = data["finished_at"]
        return cls(
            run_id=data["run_id"],
            criteria=Criteria(**{**criteria, "sources": tuple(criteria["sources"])}),
            started_at=datetime.fromisoformat(data["started_at"]),
            finished_at=datetime.fromisoformat(finished) if finished else None,
            items=[
                RunItem(
                    **{
                        **item,
                        "source_names": tuple(item["source_names"]),
                        "outcome": ItemOutcome(item["outcome"]),
                    }
                )
                for item in data["items"]
            ],
        )
