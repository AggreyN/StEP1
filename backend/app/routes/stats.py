"""The board in three numbers, for the public About page.

The only route that needs no token and returns data. So it returns counts of
the shared board and nothing else: no user, no posting, nothing that differs
by who is asking. It is safe for a browser or a CDN to cache and share, and it
says so.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.deps import get_db
from app.ratelimit import limiter, stats_limit
from app.schemas import StatsOut
from app.services import board

router = APIRouter(tags=["stats"])

# Five minutes. The numbers change once a day, when the listings refresh;
# this is how stale a cached copy may be just after that.
CACHE_SECONDS = 300


@router.get("/stats", response_model=StatsOut)
@limiter.limit(stats_limit, error_message="Too many requests.")
def stats(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"
    return board.stats(db)
