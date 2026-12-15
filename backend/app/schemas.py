"""Pydantic request/response shapes — the API contract the frontend is built
against. Field names here are load-bearing: a rename is a broken merge on the
`frontend` branch.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from app import config, limits
from app.limits import echo
from app.models import EVENT_KINDS, INTEREST_ROLES
from app.services.terms import canonical_term


def _utc_z(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# Every timestamp leaves the API in one form: UTC, to the second, with a
# trailing Z ("2026-09-29T02:42:53Z"), whatever zone or precision it was
# stored or submitted in. The frontend compares and sorts these as strings,
# and strings of one shape sort the way the instants do.
UtcDateTime = Annotated[datetime, PlainSerializer(_utc_z, return_type=str, when_used="json")]


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]


class RequestModel(BaseModel):
    """Base for everything a client sends. Unknown fields are refused, not
    dropped: a request carrying `status` or `user_id` gets a 422 naming the
    field, rather than a 200 that quietly did less than was asked.

    Refusing is the second line of defence. The first is that no route
    unpacks a body into a model: every column is assigned by name, so the
    only fields a client can set are the ones declared here.
    """

    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #


def _check_email_length(value: object) -> object:
    # Before EmailStr parses it, so an oversized value is refused for its
    # size rather than examined.
    if isinstance(value, str) and len(value) > limits.EMAIL_MAX:
        raise ValueError(f"must be at most {limits.EMAIL_MAX} characters")
    return value


def _check_password_length(value: str) -> str:
    if len(value) > limits.PASSWORD_MAX:
        raise ValueError(f"must be at most {limits.PASSWORD_MAX} characters")
    return value


def _bounded_strings(values: list[str], *, most: int, chars: int, noun: str) -> list[str]:
    """Trim, drop blanks and repeats, and refuse a list that is too long or
    holds an entry that is. Counted before cleaning: the limit is on what was
    sent."""
    if len(values) > most:
        raise ValueError(f"at most {most} {noun}, not {len(values)}")
    kept: list[str] = []
    for position, raw in enumerate(values, 1):
        item = " ".join(raw.split())
        if len(item) > chars:
            raise ValueError(f"entry {position} is longer than {chars} characters")
        if item and item not in kept:
            kept.append(item)
    return kept


class RegisterIn(RequestModel):
    email: EmailStr
    password: str
    display_name: str | None = Field(default=None, max_length=limits.DISPLAY_NAME_MAX)

    _email_length = field_validator("email", mode="before")(_check_email_length)

    @field_validator("password")
    @classmethod
    def _length(cls, v: str) -> str:
        if len(v) < config.PASSWORD_MIN_LENGTH:
            raise ValueError(f"must be at least {config.PASSWORD_MIN_LENGTH} characters")
        return _check_password_length(v)

    @field_validator("display_name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None


class LoginIn(RequestModel):
    email: EmailStr
    password: str

    _email_length = field_validator("email", mode="before")(_check_email_length)
    # No minimum here: a short password is simply a wrong one. The maximum
    # still applies, or a login attempt could make us hash a megabyte.
    _password_length = field_validator("password")(_check_password_length)


class DeleteAccountIn(RequestModel):
    # Asked for again, at the moment of deleting: a token left signed in on a
    # shared machine should not be enough to destroy an account.
    password: str | None = None

    @field_validator("password")
    @classmethod
    def _length(cls, v: str | None) -> str | None:
        return v if v is None else _check_password_length(v)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    display_name: str | None


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class MeOut(UserOut):
    onboarded: bool
    is_admin: bool


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #


class InterestIn(RequestModel):
    role: str
    rank: int = Field(ge=1, le=limits.INTERESTS_MAX)

    @field_validator("role")
    @classmethod
    def _known_role(cls, v: str) -> str:
        if v not in INTEREST_ROLES:
            # Not the whole list: with the business families it is longer
            # than any error should be. The keys are the frontend's own.
            raise ValueError(
                f"unknown role '{echo(v)}'; expected a role key such as software or ib_mna"
            )
        return v


class InterestOut(BaseModel):
    role: str
    label: str
    rank: int


class ResumeOut(BaseModel):
    filename: str
    uploaded_at: UtcDateTime
    skills: list[str]
    needs_ocr: bool


class ProfileIn(RequestModel):
    school: str = Field(min_length=1, max_length=limits.SCHOOL_MAX)
    major: str = Field(min_length=1, max_length=limits.MAJOR_MAX)
    minor: str | None = Field(default=None, max_length=limits.MINOR_MAX)
    degree_level: str = Field(min_length=1, max_length=limits.DEGREE_LEVEL_MAX)
    grad_year: int = Field(ge=2000, le=2100)
    # Optional, and not used by matching. Kept for the student's own record.
    gpa: Decimal | None = Field(default=None, ge=0, le=limits.GPA_MAX, allow_inf_nan=False)
    target_terms: list[str]
    preferred_locations: list[str]
    remote_ok: bool
    interests: list[InterestIn]
    # Present -> replaces resume_skills (lets the user delete a wrongly
    # extracted skill). Absent -> the extracted list is left alone.
    skills: list[str] | None = None
    # Which kinds of posting to be offered. Absent -> left as it was
    # (internships only, for a new profile).
    looking_for: list[Literal["internship", "new_grad"]] | None = None
    # Which feeds: tech, business or both. Absent -> left as it was (tech,
    # for a new profile).
    verticals: list[Literal["tech", "business"]] | None = None

    @field_validator("verticals")
    @classmethod
    def _verticals(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        kept = [k for k in ("tech", "business") if k in v]
        if not kept:
            raise ValueError("pick at least one: tech, business")
        return kept

    @field_validator("looking_for")
    @classmethod
    def _looking_for(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        kept = [k for k in ("internship", "new_grad") if k in v]
        if not kept:
            raise ValueError("pick at least one: internship, new_grad")
        return kept

    @field_validator("preferred_locations")
    @classmethod
    def _locations(cls, v: list[str]) -> list[str]:
        return _bounded_strings(
            v, most=limits.LOCATIONS_MAX, chars=limits.LOCATION_CHARS_MAX, noun="locations"
        )

    @field_validator("skills")
    @classmethod
    def _skills(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return _bounded_strings(
            v, most=limits.SKILLS_MAX, chars=limits.SKILL_CHARS_MAX, noun="skills"
        )

    @field_validator("target_terms")
    @classmethod
    def _terms(cls, v: list[str]) -> list[str]:
        if len(v) > limits.TERMS_MAX:
            raise ValueError(f"at most {limits.TERMS_MAX} terms, not {len(v)}")
        kept: list[str] = []
        for raw in v:
            if not raw.strip():
                continue
            term = canonical_term(raw)
            if term is None:
                raise ValueError(
                    f"'{echo(raw)}' is not a term; use a season and a year, like 'Summer 2027'"
                )
            if term not in kept:
                kept.append(term)
        return kept

    @field_validator("minor")
    @classmethod
    def _blank_minor(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @model_validator(mode="after")
    def _interests_are_a_ranking(self):
        n = len(self.interests)
        if not limits.INTERESTS_MIN <= n <= limits.INTERESTS_MAX:
            raise ValueError(
                f"interests: pick between {limits.INTERESTS_MIN} and {limits.INTERESTS_MAX} fields"
            )
        ranks = sorted(i.rank for i in self.interests)
        if ranks != list(range(1, n + 1)):
            raise ValueError(f"interests: ranks must be 1..{n} with no gaps or repeats")
        roles = [i.role for i in self.interests]
        if len(set(roles)) != n:
            raise ValueError("interests: each field may appear only once")
        return self


class ProfileOut(BaseModel):
    school: str | None
    major: str | None
    minor: str | None
    degree_level: str | None
    grad_year: int | None
    gpa: float | None
    target_terms: list[str]
    preferred_locations: list[str]
    remote_ok: bool
    looking_for: list[str]
    verticals: list[str]
    interests: list[InterestOut]
    resume: ResumeOut | None
    profile_version: int


class ProfileAccepted(BaseModel):
    profile_version: int
    state: Literal["building"] = "building"


class DigestPrefsOut(BaseModel):
    opt_in: bool


class DigestPrefsIn(RequestModel):
    opt_in: bool


class PresignIn(RequestModel):
    filename: str = Field(min_length=1, max_length=limits.FILENAME_MAX)
    content_type: str = Field(max_length=100)
    # The file's length in bytes. The upload is then held to exactly this.
    size: int

    @field_validator("size")
    @classmethod
    def _size(cls, v: int) -> int:
        if not limits.RESUME_MIN_BYTES <= v <= config.RESUME_MAX_BYTES:
            raise ValueError(
                f"a resume must be between {limits.RESUME_MIN_BYTES // 1024} KB and "
                f"{config.RESUME_MAX_BYTES / (1024 * 1024):g} MB"
            )
        return v


class PresignOut(BaseModel):
    upload_url: str
    key: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]


class CommitIn(RequestModel):
    key: str = Field(min_length=1, max_length=limits.STORAGE_KEY_MAX)
    filename: str = Field(min_length=1, max_length=limits.FILENAME_MAX)


# --------------------------------------------------------------------------- #
# Postings / feed
# --------------------------------------------------------------------------- #


class CompanyOut(BaseModel):
    name: str
    url: str | None


class SalaryOut(BaseModel):
    min: float | None
    max: float | None
    unit: str | None


class ReasonOut(BaseModel):
    code: Literal[
        "role_rank", "skills", "location", "term", "class_of", "fresh", "company", "early"
    ]
    label: str
    detail: str | None


class ApplicationRef(BaseModel):
    id: int
    status: str


class PostingOut(BaseModel):
    id: str
    title: str
    company: CompanyOut
    roles: list[str]
    role_labels: list[str]
    locations: list[str]
    is_remote: bool
    terms: list[str]
    degrees: list[str]
    url: str
    date_posted: UtcDateTime | None
    salary: SalaryOut | None
    source: str
    # "Jobright" when the link goes through that site before the employer's.
    via: str | None = None
    # Tech, business or both. Both is shown as such, so feed counts that
    # don't add up to the total read as intended.
    verticals: list[str] = []
    class_of: list[int] = []
    early_insight: bool = False
    apply_deadline: date | None = None
    kind: str
    score: int | None
    reasons: list[ReasonOut]
    saved: bool
    application: ApplicationRef | None


class FeedOut(BaseModel):
    items: list[PostingOut]
    page: int
    total: int
    has_more: bool


class FeedStatusOut(BaseModel):
    state: Literal["building", "ready"]
    pct: int
    step: str


# --------------------------------------------------------------------------- #
# Freshness
# --------------------------------------------------------------------------- #


class IngestSourceOut(BaseModel):
    source: str
    last_success_at: UtcDateTime | None
    last_attempt_at: UtcDateTime | None
    fetched: int
    upserted: int
    deactivated: int
    error: str | None


class IngestStatusOut(BaseModel):
    last_success_at: UtcDateTime | None
    next_due_at: UtcDateTime | None
    # int when it is a whole number of hours (the usual 24), so the JSON reads
    # 24 and not 24.0.
    interval_hours: int | float
    auto: bool
    running: bool
    active_postings: int
    sources: list[IngestSourceOut]


class StatsOut(BaseModel):
    """Public. Counts of the shared board, and nothing about anyone."""

    active_postings: int
    companies: int
    role_families: int
    updated_at: UtcDateTime | None


# --------------------------------------------------------------------------- #
# Applications
# --------------------------------------------------------------------------- #


class ApplicationCreateIn(RequestModel):
    posting_id: str = Field(min_length=1, max_length=limits.POSTING_ID_MAX)
    applied_at: datetime | None = None


class EventIn(RequestModel):
    kind: str
    occurred_at: datetime | None = None
    note: str | None = Field(default=None, max_length=limits.NOTE_MAX)

    @field_validator("kind")
    @classmethod
    def _known_kind(cls, v: str) -> str:
        if v not in EVENT_KINDS:
            raise ValueError(f"unknown event kind '{echo(v)}'")
        return v


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    occurred_at: UtcDateTime
    note: str | None
    source: str


class ApplicationSummaryOut(BaseModel):
    id: int
    posting: PostingOut
    status: str
    applied_at: UtcDateTime | None
    last_event_at: UtcDateTime | None


class ApplicationDetailOut(ApplicationSummaryOut):
    events: list[EventOut]
    next_transitions: list[str]


class ApplicationListOut(BaseModel):
    items: list[ApplicationSummaryOut]


# --------------------------------------------------------------------------- #
# Reviews
# --------------------------------------------------------------------------- #


class ReviewIn(RequestModel):
    # Strict: a JSON number, whole. Not "5", not 4.5, not true.
    rating: StrictInt = Field(ge=1, le=5)
    body: str

    @field_validator("body")
    @classmethod
    def _trimmed(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("write something before sending")
        if len(v) > limits.REVIEW_BODY_MAX:
            raise ValueError(f"must be at most {limits.REVIEW_BODY_MAX:,} characters")
        if "\x00" in v:
            # PostgreSQL text cannot hold it; refuse it here, by name.
            raise ValueError("can't contain a null character")
        return v


class ReviewOut(BaseModel):
    id: int
    rating: int
    body: str
    created_at: UtcDateTime


class ReviewerOut(BaseModel):
    email: str
    display_name: str | None


class AdminReviewOut(ReviewOut):
    user: ReviewerOut | None


class AdminReviewsOut(BaseModel):
    items: list[AdminReviewOut]
    page: int
    total: int
    has_more: bool
    average_rating: float | None


# --------------------------------------------------------------------------- #
# Admin: users
# --------------------------------------------------------------------------- #


class AdminUserRow(BaseModel):
    id: int
    email: str
    display_name: str | None
    created_at: UtcDateTime
    onboarded: bool
    school: str | None
    major: str | None
    grad_year: int | None
    applications: int
    saved: int
    tailored_resumes: int
    has_resume: bool
    last_active_at: UtcDateTime | None


class AdminUsersOut(BaseModel):
    items: list[AdminUserRow]
    page: int
    total: int
    has_more: bool


class AdminUserIdentity(BaseModel):
    id: int
    email: str
    display_name: str | None
    created_at: UtcDateTime
    is_admin: bool


class AdminUserReviewOut(BaseModel):
    id: int
    rating: int
    body: str
    created_at: UtcDateTime


class AdminResumeFileOut(BaseModel):
    url: str
    filename: str
    expires_at: UtcDateTime


class ResumePostingRef(BaseModel):
    id: str
    title: str
    company: str


class ResumeSummaryOut(BaseModel):
    id: int
    name: str
    created_at: UtcDateTime
    updated_at: UtcDateTime
    posting: ResumePostingRef | None


class AdminUserDetailOut(BaseModel):
    user: AdminUserIdentity
    profile: ProfileOut | None
    saved: list[PostingOut]
    applications: list[ApplicationDetailOut]
    resumes: list[ResumeSummaryOut]
    reviews: list[AdminUserReviewOut]


# --------------------------------------------------------------------------- #
# Resumes as documents: the base resume, tailored drafts, saved resumes
# --------------------------------------------------------------------------- #


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("can't contain a null character")
    return value


def _text(most: int, least: int = 0):
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=least, max_length=most),
        AfterValidator(_no_nul),
    ]


class ResumeEntry(RequestModel):
    heading: _text(limits.RESUME_FIELD_MAX) = ""
    right: _text(limits.RESUME_FIELD_MAX) = ""
    sub: _text(limits.RESUME_FIELD_MAX) = ""
    sub_right: _text(limits.RESUME_FIELD_MAX) = ""
    lines: list[_text(limits.RESUME_LINE_MAX)] = Field(
        default_factory=list, max_length=limits.RESUME_LINES_MAX
    )

    @field_validator("lines")
    @classmethod
    def _no_blank_lines(cls, v: list[str]) -> list[str]:
        return [line for line in v if line]


class ResumeSection(RequestModel):
    title: _text(limits.RESUME_TITLE_MAX, 1)
    entries: list[ResumeEntry] = Field(default_factory=list, max_length=limits.RESUME_ENTRIES_MAX)


class ResumeDoc(RequestModel):
    """A resume as data. Rendered to PDF and DOCX in this order: name,
    contact line, then each section's entries. An entry with a heading is an
    experience-style block (heading and right on one row, sub and sub_right on
    the next, lines as bullets); without one, its lines are plain rows (a
    skills section)."""

    name: _text(limits.RESUME_NAME_MAX, 1)
    contact: list[_text(limits.RESUME_CONTACT_CHARS_MAX, 1)] = Field(
        default_factory=list, max_length=limits.RESUME_CONTACT_MAX
    )
    sections: list[ResumeSection] = Field(
        default_factory=list, max_length=limits.RESUME_SECTIONS_MAX
    )


class BaseResume(ResumeDoc):
    """A person's own resume, as they confirmed it: the only source of truth
    for tailoring. skill_inventory is every skill they can defend."""

    skill_inventory: list[_text(limits.RESUME_INVENTORY_CHARS_MAX, 1)] = Field(
        default_factory=list, max_length=limits.RESUME_INVENTORY_MAX
    )


class TailorIn(RequestModel):
    posting_id: str | None = Field(default=None, min_length=1, max_length=limits.POSTING_ID_MAX)
    job_text: str | None = Field(default=None, max_length=limits.JOB_TEXT_MAX)

    @model_validator(mode="after")
    def _exactly_one(self):
        has_posting = self.posting_id is not None
        has_text = bool(self.job_text and self.job_text.strip())
        if has_posting == has_text:
            raise ValueError("give exactly one of posting_id or job_text")
        if "\x00" in (self.job_text or ""):
            raise ValueError("job_text: can't contain a null character")
        return self


class TailorReport(BaseModel):
    fit: str
    changes: list[str]
    gaps: list[str]
    question: str | None


class TailorOut(BaseModel):
    draft: ResumeDoc
    report: TailorReport
    suggested_name: str


class SavedResumeIn(RequestModel):
    name: _text(limits.SAVED_RESUME_NAME_MAX, 1)
    doc: ResumeDoc
    posting_id: str | None = Field(default=None, min_length=1, max_length=limits.POSTING_ID_MAX)


class SavedResumeUpdate(RequestModel):
    name: _text(limits.SAVED_RESUME_NAME_MAX, 1) | None = None
    doc: ResumeDoc | None = None


class ResumeFullOut(ResumeSummaryOut):
    doc: ResumeDoc


class ResumeListOut(BaseModel):
    items: list[ResumeSummaryOut]


def document(model: BaseModel) -> dict:
    """A validated document (a ResumeDoc, a BaseResume) as JSON, to store
    whole in a JSONB column. Every key in it is one the model declares;
    nothing a client sent past the schema survives validation to get here.
    This is not a request body unpacked into a row: no column is set from it
    by name."""
    return model.model_dump(mode="json")


# --------------------------------------------------------------------------- #
# The assistant
# --------------------------------------------------------------------------- #


class ChatIn(RequestModel):
    message: str
    # Absent: a new conversation. Present: one of the caller's own, or a 404.
    conversation_id: StrictInt | None = Field(default=None, ge=1)

    @field_validator("message")
    @classmethod
    def _trimmed(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("write something before sending")
        if len(v) > limits.CHAT_MESSAGE_MAX:
            raise ValueError(f"must be at most {limits.CHAT_MESSAGE_MAX:,} characters")
        if "\x00" in v:
            # PostgreSQL text cannot hold it; refuse it here, by name.
            raise ValueError("can't contain a null character")
        return v


class ChatMessageOut(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    # The tools an answer was built from, shown under it. Empty for the user's.
    looked_at: list[str]


class ChatOut(BaseModel):
    conversation_id: int
    message: ChatMessageOut
    looked_at: list[str]


class ChatConversationOut(BaseModel):
    id: int
    title: str
    created_at: datetime
    last_message_at: datetime


class ChatConversationListOut(BaseModel):
    items: list[ChatConversationOut]


class ChatConversationDetailOut(ChatConversationOut):
    messages: list[ChatMessageOut]
