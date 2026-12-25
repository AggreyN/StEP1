"""Posting lookup and serialization, shared by every route that returns one.

A posting is addressed in the API as "{source}:{source_id}". Every posting
object carries `saved` and `application` for the *current* user, so a card can
render its buttons without a second request.
"""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import limits
from app.models import (
    INTEREST_ROLES,
    Application,
    Company,
    MatchScore,
    Posting,
    Profile,
    SavedPosting,
)
from app.schemas import ApplicationRef, CompanyOut, PostingOut, SalaryOut
from app.services import dedupe
from app.sources.roles import OTHER, ROLE_LABELS

# Roles the feed can be narrowed to: every field a student can rank, and the
# classifier's catch-all.
FILTERABLE_ROLES = frozenset({*INTEREST_ROLES, OTHER})


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def feed_conditions(
    profile: Profile,
    *,
    roles: Sequence[str] = (),
    location: str | None = None,
    term: str | None = None,
    min_score: int | None = None,
    remote: bool | None = None,
    kind: str | None = None,
    vertical: str | None = None,
    company: str | None = None,
    tier: str | None = None,
) -> list:
    """Which of a user's scored postings their feed shows, with its filters,
    as WHERE conditions over Posting joined to MatchScore. The feed route and
    the assistant's search_feed both build on this, so the assistant can
    never describe a feed the page would not show. Arguments are trusted:
    each caller validates its own input first."""
    conditions = [
        MatchScore.user_id == profile.user_id,
        # Filtered on read: a posting that closed since scoring drops out now,
        # not at the next rescore.
        Posting.active.is_(True),
        Posting.is_visible.is_(True),
        dedupe.SHOWN,
    ]
    if roles:
        conditions.append(Posting.roles.overlap(list(roles)))
    if location and location.strip():
        loc = func.unnest(Posting.locations).column_valued("loc")
        pattern = f"%{escape_like(location.strip())}%"
        conditions.append(select(1).where(loc.ilike(pattern, escape="\\")).exists())
    if term and term.strip():
        conditions.append(Posting.terms.any(term.strip()))
    if min_score is not None:
        conditions.append(MatchScore.score >= min_score)
    if remote:
        conditions.append(Posting.is_remote.is_(True))
    # looking_for is already a hard filter (only those kinds are scored);
    # this narrows within it, and again on read in case scores predate a change.
    kinds = [k for k in (profile.looking_for or ["internship"]) if kind in (None, k)]
    conditions.append(Posting.kind.in_(kinds))
    # The same for verticals. Read off the copy shown, which carries every
    # copy's verticals (dedupe.py), so a tech list's copy of a business role
    # is still found under business.
    wanted = [v for v in (profile.verticals or ["tech"]) if vertical in (None, v)]
    conditions.append(Posting.verticals.overlap(wanted))
    # EXISTS, not a join, so every caller's query keeps its shape.
    employer = select(1).where(Company.id == Posting.company_id)
    if company and company.strip():
        pattern = f"%{escape_like(company.strip())}%"
        conditions.append(employer.where(Company.name.ilike(pattern, escape="\\")).exists())
    if tier:
        conditions.append(employer.where(Company.tier == tier).exists())
    return conditions


def get_by_public_id(db: Session, public_id: str) -> Posting:
    """Resolve "{source}:{source_id}" or raise 404. Inactive postings resolve
    too: a saved or applied-to posting must stay reachable after it closes."""
    source, sep, source_id = (public_id or "").partition(":")
    posting = None
    # Nothing longer than the columns can exist, so it is not looked up.
    if sep and source and source_id and len(public_id) <= limits.POSTING_ID_MAX:
        posting = db.scalar(
            select(Posting)
            .options(joinedload(Posting.company))
            .where(Posting.source == source, Posting.source_id == source_id)
        )
    if posting is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That posting doesn't exist.")
    return posting


def _via(source: str) -> str | None:
    """The site a list's links go through first, for lists that don't link
    straight to the employer."""
    from app.sources.backfill import ALL_SOURCES

    found = ALL_SOURCES.get(source)
    return found.via if found else None


def _salary(p: Posting) -> SalaryOut | None:
    if p.salary_min is None and p.salary_max is None:
        return None
    return SalaryOut(
        min=float(p.salary_min) if p.salary_min is not None else None,
        max=float(p.salary_max) if p.salary_max is not None else None,
        unit=p.salary_unit,
    )


def serialize(
    postings: list[Posting],
    db: Session,
    user_id: int,
    scores: dict[int, tuple[int, list]] | None = None,
) -> list[PostingOut]:
    """Postings -> contract shape, in the order given. Three queries for the
    whole page (scores, saved, applications), never one per posting."""
    ids = [p.id for p in postings]
    if not ids:
        return []
    if scores is None:
        scores = {
            pid: (score, reasons)
            for pid, score, reasons in db.execute(
                select(MatchScore.posting_id, MatchScore.score, MatchScore.reasons).where(
                    MatchScore.user_id == user_id, MatchScore.posting_id.in_(ids)
                )
            )
        }
    saved = set(
        db.scalars(
            select(SavedPosting.posting_id).where(
                SavedPosting.user_id == user_id, SavedPosting.posting_id.in_(ids)
            )
        )
    )
    applications = {
        pid: ApplicationRef(id=aid, status=st)
        for pid, aid, st in db.execute(
            select(Application.posting_id, Application.id, Application.status).where(
                Application.user_id == user_id, Application.posting_id.in_(ids)
            )
        )
    }

    out = []
    for p in postings:
        score, reasons = scores.get(p.id, (None, []))
        out.append(
            PostingOut(
                id=p.public_id,
                title=p.title,
                company=CompanyOut(
                    name=p.company_name or (p.company.name if p.company else "Unknown"),
                    url=p.company.url if p.company else None,
                ),
                roles=list(p.roles),
                role_labels=[ROLE_LABELS.get(r, r) for r in p.roles],
                locations=list(p.locations),
                is_remote=p.is_remote,
                terms=list(p.terms),
                degrees=list(p.degrees),
                url=p.url,
                date_posted=p.date_posted,
                salary=_salary(p),
                source=p.source,
                via=_via(p.source),
                verticals=list(p.verticals or []),
                class_of=list(p.class_of or []),
                early_insight=bool(p.early_insight),
                apply_deadline=p.apply_deadline,
                kind=p.kind or "internship",
                score=score,
                reasons=reasons,
                saved=p.id in saved,
                application=applications.get(p.id),
            )
        )
    return out
