"""The weekly digest: opting in or out, and the one-click unsubscribe link
that works from an email client with nobody signed in.

Content and send cadence live in services/digest.py. This module is just the
two doors into that: the account-settings toggle (authenticated), and the
link at the bottom of every digest (not — see services/ses_email.py for why
a signed token stands in for a session here).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.deps import current_user, get_db
from app.models import Profile, User
from app.schemas import DigestPrefsIn, DigestPrefsOut
from app.services import ses_email

router = APIRouter(tags=["digest"])

_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>StEP1</title></head>
<body style="font-family:Arial,sans-serif;background:#f7f1e6;color:#2b1d13;
             display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;">
  <div style="max-width:420px;padding:28px;text-align:center;">
    <div style="font-size:17px;font-weight:600;margin-bottom:12px;">
      St<span style="color:#6f4325;">EP</span>1
    </div>
    <p style="font-size:14px;">{message}</p>
  </div>
</body></html>"""


@router.get("/profile/digest", response_model=DigestPrefsOut)
def get_digest_prefs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile = db.get(Profile, user.id)
    return DigestPrefsOut(opt_in=bool(profile and profile.weekly_digest_opt_in))


@router.patch("/profile/digest", response_model=DigestPrefsOut)
def set_digest_prefs(
    body: DigestPrefsIn, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    profile = db.get(Profile, user.id)
    if profile is None:
        profile = Profile(user_id=user.id, profile_version=0)
        db.add(profile)
    profile.weekly_digest_opt_in = body.opt_in
    db.commit()
    return DigestPrefsOut(opt_in=profile.weekly_digest_opt_in)


@router.get("/unsubscribe/digest", response_class=HTMLResponse)
def unsubscribe_digest(token: str, db: Session = Depends(get_db)):
    user_id = ses_email.verify_unsubscribe_token(token)
    if user_id is None:
        return Response(
            _PAGE.format(message="That unsubscribe link isn't valid."),
            media_type="text/html",
            status_code=400,
        )
    profile = db.get(Profile, user_id)
    if profile is not None:
        profile.weekly_digest_opt_in = False
        db.commit()
    message = (
        "You're unsubscribed from the weekly email. "
        "You can turn it back on any time from your account."
    )
    return Response(_PAGE.format(message=message), media_type="text/html")
