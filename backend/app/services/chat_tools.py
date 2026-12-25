"""The assistant's tools: reads of the signed-in user's own data, and the
public board counts. Nothing here writes, and nothing can be made to.

The rule that does the work: every tool gets `user_id` as a Python argument
from the authenticated request, never from the model. No tool's schema names
a person, so no prompt can ask for someone else's rows; and run() refuses any
argument a schema does not declare, `user_id` included. A model id the model
does supply (get_application's) is looked up with user_id as well, and a
miss reads "not found" whether the row is someone else's or does not exist.

What a tool returns is read by the model, and some of it (posting titles,
company names, places) comes from public lists anyone can edit. So every
result is capped, in rows and in characters, and fenced: wrapped in
<tool_result> tags, with the fence token removed from inside first so the
content cannot close its own fence.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app import limits
from app.models import Application, Company, MatchScore, Posting, Profile, SavedPosting
from app.services import board, dedupe, postings, timeline
from app.services.company_tiers import TIER_NAMES
from app.sources.roles import ROLE_LABELS

ROWS_MAX = 25
TEXT_MAX = 500
FENCE = "tool_result"
# The bare token, not a tag pattern: with the word gone, no spacing, casing
# or bracket trick can rebuild a tag that closes the fence.
_FENCE_TOKEN = re.compile(FENCE, re.I)

STATUSES = tuple(timeline.TRANSITIONS)


class ToolError(Exception):
    """What the model is told instead of a result. Safe to show it."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    fn: Callable[..., Any]

    @property
    def spec(self) -> dict:
        """The toolSpec Converse takes."""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {"json": self.schema},
        }


def _object(properties: dict | None = None, required: tuple[str, ...] = ()) -> dict:
    return {
        "type": "object",
        "properties": properties or {},
        "required": list(required),
        "additionalProperties": False,
    }


def _iso(value: datetime | None) -> str | None:
    # To the second, as /stats has it: microseconds are tokens, not meaning.
    return value.replace(microsecond=0).isoformat() if value else None


def _days_since(value: datetime | None, now: datetime) -> int | None:
    # Worked out here, not left to the model: date arithmetic is where a
    # language model is least reliable.
    return (now - value).days if value else None


def _posting(p: Posting) -> dict:
    return {
        "posting_id": f"{p.source}:{p.source_id}",
        "title": p.title,
        "company": p.company_name or "Unknown company",
        "locations": list(p.locations or [])[:5],
        "remote": p.is_remote,
        "terms": list(p.terms or []),
        "kind": p.kind,
        "verticals": list(p.verticals or []),
        "class_of": list(p.class_of or []),
        "early_program": bool(p.early_insight),
        "apply_by": p.apply_deadline.isoformat() if p.apply_deadline else None,
        "date_posted": _iso(p.date_posted),
        "url": p.url,
        "open": bool(p.active and p.is_visible),
    }


# --------------------------------------------------------------------------- #
# The tools. Each takes (db, user_id, args): args is what the model chose,
# already checked against the tool's schema, and read here key by key. It is
# never unpacked into a call (tests/test_field_tampering.py holds every
# service to that), so a key no schema declares has nowhere to go.
# --------------------------------------------------------------------------- #


def get_profile(db: Session, user_id: int, args: dict) -> dict:
    profile = db.get(Profile, user_id)
    if profile is None or profile.onboarded_at is None:
        return {"onboarded": False}
    # The extracted skills, never the resume text: advice needs the one, and
    # the document stays where it is.
    return {
        "onboarded": True,
        "major": profile.major,
        "minor": profile.minor,
        "degree_level": profile.degree_level,
        "grad_year": profile.grad_year,
        "target_terms": list(profile.target_terms or []),
        "preferred_locations": list(profile.preferred_locations or []),
        "remote_ok": profile.remote_ok,
        "looking_for": list(profile.looking_for or ["internship"]),
        "verticals": list(profile.verticals or ["tech"]),
        "ranked_interests": [
            {"rank": i.rank, "field": ROLE_LABELS[i.role]}
            for i in sorted(profile.interests, key=lambda i: i.rank)
        ],
        "skills": list(profile.resume_skills or []),
    }


def _summary(a: Application, now: datetime) -> dict:
    last = a.events[-1] if a.events else None
    return {
        "application_id": a.id,
        "title": a.posting.title,
        "company": a.posting.company_name or "Unknown company",
        "status": a.status,
        "applied_at": _iso(a.applied_at),
        "last_event": {"kind": last.kind, "occurred_at": _iso(last.occurred_at)} if last else None,
        "days_since_last_event": _days_since(a.last_event_at, now),
    }


def list_applications(db: Session, user_id: int, args: dict) -> dict:
    mine = [Application.user_id == user_id]
    if args.get("status") is not None:
        mine.append(Application.status == args["status"])
    total = db.scalar(select(func.count()).select_from(Application).where(*mine))
    rows = db.scalars(
        select(Application)
        .options(joinedload(Application.posting), selectinload(Application.events))
        .where(*mine)
        .order_by(Application.last_event_at.desc().nulls_last(), Application.id.desc())
        .limit(ROWS_MAX)
    ).unique()
    now = datetime.now(UTC)
    return {"count": total, "applications": [_summary(a, now) for a in rows]}


def get_application(db: Session, user_id: int, args: dict) -> dict:
    application = db.scalar(
        select(Application)
        .options(joinedload(Application.posting), selectinload(Application.events))
        .where(Application.id == args["application_id"], Application.user_id == user_id)
    )
    # The same answer for someone else's as for one that never existed.
    if application is None:
        raise ToolError("No application with that id.")
    now = datetime.now(UTC)
    return {
        **_summary(application, now),
        "posting": _posting(application.posting),
        "events": [
            {"kind": e.kind, "occurred_at": _iso(e.occurred_at), "note": e.note, "source": e.source}
            for e in application.events
        ],
        # What the timeline screen offers next. The assistant can point at
        # these; it cannot record them.
        "can_record_next": timeline.next_transitions(application.status),
    }


def list_saved(db: Session, user_id: int, args: dict) -> dict:
    total = db.scalar(
        select(func.count()).select_from(SavedPosting).where(SavedPosting.user_id == user_id)
    )
    rows = db.execute(
        select(Posting, SavedPosting.created_at, MatchScore.score)
        .join(SavedPosting, SavedPosting.posting_id == Posting.id)
        .outerjoin(
            MatchScore, and_(MatchScore.posting_id == Posting.id, MatchScore.user_id == user_id)
        )
        .where(SavedPosting.user_id == user_id)
        .order_by(SavedPosting.created_at.desc(), Posting.id)
        .limit(ROWS_MAX)
    ).all()
    return {
        "count": total,
        "saved": [
            {**_posting(p), "saved_at": _iso(saved_at), "score": score}
            for p, saved_at, score in rows
        ],
    }


def search_feed(db: Session, user_id: int, args: dict) -> dict:
    profile = db.get(Profile, user_id)
    if profile is None or profile.onboarded_at is None:
        raise ToolError("This person has not finished their profile, so there is no feed yet.")
    # The feed page's own conditions. Scores are read as cached: rescoring
    # writes, and this tool does not.
    role = args.get("role")
    conditions = postings.feed_conditions(
        profile,
        roles=[role] if role else (),
        location=args.get("location"),
        term=args.get("term"),
        min_score=args.get("min_score"),
        remote=args.get("remote_only"),
        vertical=args.get("vertical"),
        company=args.get("company"),
        tier=args.get("tier"),
    )
    joined = (Posting, MatchScore.score, MatchScore.reasons)
    total = db.scalar(
        select(func.count())
        .select_from(Posting)
        .join(MatchScore, MatchScore.posting_id == Posting.id)
        .where(*conditions)
    )
    rows = db.execute(
        select(*joined)
        .join(MatchScore, MatchScore.posting_id == Posting.id)
        .where(*conditions)
        .order_by(MatchScore.score.desc(), Posting.date_posted.desc().nulls_last(), Posting.id)
        .limit(ROWS_MAX)
    ).all()
    return {
        "count": total,
        "postings": [
            {**_posting(p), "score": score, "why": [r.get("label") for r in reasons or []]}
            for p, score, reasons in rows
        ],
    }


def get_board_stats(db: Session, user_id: int, args: dict) -> dict:
    stats = board.stats(db)
    return {
        "active_postings": stats.active_postings,
        "companies": stats.companies,
        "role_families": stats.role_families,
        "updated_at": _iso(stats.updated_at),
    }


def list_top_employers(db: Session, user_id: int, args: dict) -> dict:
    """Board-wide, like get_board_stats: nothing about the caller."""
    conditions = [Posting.active.is_(True), Posting.is_visible.is_(True), dedupe.SHOWN]
    if args.get("vertical"):
        conditions.append(Posting.verticals.overlap([args["vertical"]]))
    if args.get("tier"):
        conditions.append(Company.tier == args["tier"])
    open_postings = func.count(Posting.id)
    rows = db.execute(
        select(Company.name, Company.tier, Company.employee_count, open_postings)
        .join(Posting, Posting.company_id == Company.id)
        .where(*conditions)
        .group_by(Company.id)
        .order_by(Company.employee_count.desc().nulls_last(), open_postings.desc(), Company.id)
        .limit(args.get("limit") or 10)
    ).all()
    return {
        "employers": [
            {"company": name, "tier": tier, "employees": employees, "open_postings": n}
            for name, tier, employees, n in rows
        ]
    }


_ROLE_CHOICES = ", ".join(
    f"{key} ({ROLE_LABELS[key]})" for key in sorted(postings.FILTERABLE_ROLES)
)

TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "get_profile",
            "The student's profile: major, graduation year, target terms, preferred "
            "locations, ranked fields of interest, and the skills read from their resume.",
            _object(),
            get_profile,
        ),
        Tool(
            "list_applications",
            "The student's tracked applications, most recently active first, each with "
            "its status, its last event and how many days ago that was.",
            _object(
                {
                    "status": {
                        "type": "string",
                        "enum": list(STATUSES),
                        "description": "Only applications with this status.",
                    }
                }
            ),  # fmt: skip
            list_applications,
        ),
        Tool(
            "get_application",
            "One of the student's applications with its full event timeline and the "
            "events they could record next.",
            _object({"application_id": {"type": "integer", "minimum": 1}}, ("application_id",)),
            get_application,
        ),
        Tool(
            "list_saved",
            "Postings the student saved, newest first, with their match score.",
            _object(),
            list_saved,
        ),
        Tool(
            "search_feed",
            "The student's own scored feed of open postings, best match first. Every "
            f"filter is optional. Roles: {_ROLE_CHOICES}.",
            _object(
                {
                    "role": {"type": "string", "enum": sorted(postings.FILTERABLE_ROLES)},
                    "location": {
                        "type": "string",
                        "maxLength": limits.FILTER_LOCATION_MAX,
                        "description": "Part of a place name, e.g. 'DC' or 'New York'.",
                    },
                    "term": {
                        "type": "string",
                        "maxLength": limits.FILTER_TERM_MAX,
                        "description": "Exact term, e.g. 'Summer 2027'.",
                    },
                    "min_score": {"type": "integer", "minimum": 0, "maximum": 100},
                    "remote_only": {"type": "boolean"},
                    "vertical": {"type": "string", "enum": ["tech", "business"]},
                    "company": {
                        "type": "string",
                        "maxLength": 120,
                        "description": "Part of a company name, e.g. 'Capital One'.",
                    },
                    "tier": {
                        "type": "string",
                        "enum": list(TIER_NAMES),
                        "description": "Company size band by headcount.",
                    },
                }  # fmt: skip
            ),
            search_feed,
        ),
        Tool(
            "get_board_stats",
            "Counts for the whole board: open postings, companies, role families, and "
            "when the listings were last refreshed. Nothing about this student.",
            _object(),
            get_board_stats,
        ),
        Tool(
            "list_top_employers",
            "Companies hiring on the board, largest employers first, with how many "
            "postings each has open. Size is public headcount data: mega is 50,000 or "
            "more employees, large 5,000 or more, mid 500 or more, small under 500; "
            "null means no size on record. Nothing about this student.",
            _object(
                {
                    "vertical": {"type": "string", "enum": ["tech", "business"]},
                    "tier": {"type": "string", "enum": list(TIER_NAMES)},
                    "limit": {"type": "integer", "minimum": 1, "maximum": ROWS_MAX},
                }
            ),
            list_top_employers,
        ),
    )
}


def specs() -> list[dict]:
    return [t.spec for t in TOOLS.values()]


# --------------------------------------------------------------------------- #
# Running a tool the model asked for
# --------------------------------------------------------------------------- #

_TYPES = {
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}


def _problem(schema: dict, args: Any) -> str | None:
    """What is wrong with the model's arguments, or None. Anything the schema
    does not declare is refused, a user id included."""
    if not isinstance(args, dict):
        return "Arguments must be an object."
    declared = schema["properties"]
    extra = sorted(str(k)[:40] for k in set(args) - set(declared))
    if extra:
        takes = ", ".join(declared) or "no arguments"
        return f"Unexpected argument(s): {', '.join(extra)}. This tool takes {takes}."
    for name in schema["required"]:
        if name not in args:
            return f"Missing argument: {name}."
    for name, value in args.items():
        rule = declared[name]
        if not _TYPES[rule["type"]](value):
            return f"{name} must be a {rule['type']}."
        if "enum" in rule and value not in rule["enum"]:
            return f"{name} must be one of: {', '.join(map(str, rule['enum']))}."
        if rule["type"] == "string" and len(value) > rule.get("maxLength", TEXT_MAX):
            return f"{name} is too long."
        if rule["type"] == "integer" and not (
            rule.get("minimum", value) <= value <= rule.get("maximum", value)
        ):
            return f"{name} is out of range."
    return None


def _cap(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= TEXT_MAX else value[:TEXT_MAX] + "..."
    if isinstance(value, list):
        return [_cap(v) for v in value[:ROWS_MAX]]
    if isinstance(value, dict):
        return {k: _cap(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        return float(value)
    return value


def fence(data: Any) -> str:
    """`data` as capped JSON inside <tool_result> tags, with the fence token
    removed from inside so the content cannot close its own fence."""
    text = json.dumps(_cap(data), ensure_ascii=False, default=str)
    # Until none is left: removing one can join its neighbours into another
    # ("tool_tool_resultresult").
    while _FENCE_TOKEN.search(text):
        text = _FENCE_TOKEN.sub("", text)
    return f"<{FENCE}>\n{text}\n</{FENCE}>"


def run(db: Session, user_id: int, name: str, args: Any) -> tuple[str, bool]:
    """Run the named tool for `user_id`, which comes from the authenticated
    request and never from the model. Returns the fenced text for the model,
    and whether the tool ran."""
    tool = TOOLS.get(name)
    if tool is None:
        return fence({"error": f"There is no tool called {str(name)[:60]!r}."}), False
    problem = _problem(tool.schema, args)
    if problem:
        return fence({"error": problem}), False
    try:
        return fence(tool.fn(db, user_id, args)), True
    except ToolError as exc:
        return fence({"error": str(exc)}), False
