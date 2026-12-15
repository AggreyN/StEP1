"""The scored feed and the status endpoint behind the "building" screen."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import limits
from app.deps import current_user, get_db
from app.models import MatchScore, Posting, Profile, User
from app.schemas import FeedOut, FeedStatusOut
from app.services import feed_state, postings

router = APIRouter(tags=["feed"])


def onboarded_profile(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Profile:
    profile = db.get(Profile, user.id)
    if profile is None or profile.onboarded_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Complete onboarding first")
    return profile


_NEWEST = Posting.date_posted.desc().nulls_last()
_BEST = MatchScore.score.desc()
# Posting.id last in both: many postings share a date or a score, and without
# a final unique key Postgres may order ties differently from one page to the
# next, so a posting could appear twice or not at all while paging.
_ORDER = {
    "recent": (_NEWEST, _BEST, Posting.id),
    "score": (_BEST, _NEWEST, Posting.id),
}


@router.get("/feed", response_model=FeedOut)
def feed(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    roles: str | None = Query(
        None,
        # Every role key, comma-separated, fits in well under this.
        max_length=limits.FILTER_ROLES_MAX * 40,
        description="Comma-separated role keys; any match.",
    ),
    location: str | None = Query(
        None, max_length=limits.FILTER_LOCATION_MAX, description="Substring of any location."
    ),
    term: str | None = Query(
        None, max_length=limits.FILTER_TERM_MAX, description='Exact term, e.g. "Summer 2027".'
    ),
    min_score: int | None = Query(None, ge=0, le=100),
    remote: bool | None = Query(None, description="true -> remote postings only."),
    kind: Literal["internship", "new_grad"] | None = Query(
        None, description="Narrow to one kind, within what the profile is looking for."
    ),
    vertical: Literal["tech", "business"] | None = Query(
        None, description="Narrow to one vertical, within the profile's."
    ),
    sort: Literal["recent", "score"] = Query(
        "recent", description="recent: newest first (default). score: best match first."
    ),
    profile: Profile = Depends(onboarded_profile),
    db: Session = Depends(get_db),
):
    # Cheap when current; when stale the rescore takes well under a second,
    # so the feed never serves scores from an older profile.
    feed_state.ensure_current(db, profile)

    wanted = [r.strip() for r in (roles or "").split(",") if r.strip()]
    if len(wanted) > limits.FILTER_ROLES_MAX:
        raise HTTPException(
            422, f"roles: at most {limits.FILTER_ROLES_MAX} roles, not {len(wanted)}"
        )
    unknown = sorted(set(wanted) - postings.FILTERABLE_ROLES)
    if unknown:
        raise HTTPException(422, f"roles: unknown role '{limits.echo(unknown[0])}'")
    conditions = postings.feed_conditions(
        profile,
        roles=wanted,
        location=location,
        term=term,
        min_score=min_score,
        remote=remote,
        kind=kind,
        vertical=vertical,
    )

    joined = select(Posting, MatchScore.score, MatchScore.reasons).join(
        MatchScore, MatchScore.posting_id == Posting.id
    )
    total = db.scalar(
        select(func.count())
        .select_from(Posting)
        .join(MatchScore, MatchScore.posting_id == Posting.id)
        .where(*conditions)
    )
    rows = db.execute(
        joined.options(joinedload(Posting.company))
        .where(*conditions)
        .order_by(*_ORDER[sort])
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()

    scores = {p.id: (score, reasons) for p, score, reasons in rows}
    items = postings.serialize([p for p, _, _ in rows], db, profile.user_id, scores)
    return FeedOut(items=items, page=page, total=total, has_more=page * page_size < total)


@router.get("/feed/status", response_model=FeedStatusOut)
def feed_status(profile: Profile = Depends(onboarded_profile), db: Session = Depends(get_db)):
    return feed_state.status(db, profile)
