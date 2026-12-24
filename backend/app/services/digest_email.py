"""Renders the two emails: the weekly digest (counts, suggestions, a real
quote) and the ghost notice (services/ghost_notice.py).

Colors and type are the site's own (frontend/src/app/globals.css), as literal
hex values — email clients do not read CSS custom properties, and most strip
a <style> block's :root entirely. The light palette only: a client's own dark
mode (not this app's) would otherwise invert colors chosen for a light card,
which is worse than one palette everywhere.
"""

from __future__ import annotations

from app import config
from app.services.quotes import Quote

BG = "#f7f1e6"
SURFACE = "#ffffff"
SURFACE_2 = "#f1e8d9"
BORDER = "#e6dac6"
TEXT = "#2b1d13"
MUTED = "#5e4b3c"
ACCENT = "#6f4325"
ACCENT_SOFT = "#f3e7d6"
ACCENT_TEXT = "#6a3f22"

SANS = "'IBM Plex Sans', Arial, sans-serif"
SERIF = "'Source Serif 4', Georgia, serif"
MONO = "'IBM Plex Mono', ui-monospace, Menlo, monospace"

# Short style fragments, reused across tags, so no one line builds its whole
# inline style in one breath.
_LABEL = f"font-family:{SANS};font-size:12px;color:{MUTED};"
_BODY = f"font-family:{SANS};font-size:14px;color:{TEXT};"
_MUTED_BODY = f"font-family:{SANS};font-size:14px;color:{MUTED};"


def _count(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}"


def subject(new_matches: int, waiting: int) -> str:
    parts = []
    if new_matches:
        parts.append(_count(new_matches, "new match", "new matches"))
    if waiting:
        parts.append(f"{waiting:,} waiting on a reply")
    return "Your week on StEP1" + (": " + ", ".join(parts) if parts else "")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _stat(number: int, label: str) -> str:
    box = f"background:{SURFACE_2};border:1px solid {BORDER};"
    box += "border-radius:4px;padding:14px 10px;"
    num = f"font-family:{MONO};font-size:26px;font-weight:600;color:{TEXT};"
    return (
        '<td style="padding:0 8px;" align="center">\n'
        f'  <div style="{box}">\n'
        f'    <div style="{num}">{number}</div>\n'
        f'    <div style="{_LABEL}margin-top:2px;">{_esc(label)}</div>\n'
        "  </div>\n"
        "</td>"
    )


def _suggestion_row(title: str, company: str, location: str, url: str) -> str:
    where = _esc(location) if location else "Remote or on-site varies"
    link = f"font-family:{SANS};font-size:14px;font-weight:600;"
    link += f"color:{ACCENT_TEXT};text-decoration:none;"
    sub = f"font-family:{SANS};font-size:13px;color:{MUTED};margin-top:2px;"
    return (
        "<tr>\n"
        f'  <td style="padding:10px 0;border-bottom:1px solid {BORDER};">\n'
        f'    <a href="{_esc(url)}" style="{link}">{_esc(title)}</a>\n'
        f'    <div style="{sub}">{_esc(company)} · {where}</div>\n'
        "  </td>\n"
        "</tr>"
    )


def build_html(
    *,
    display_name: str | None,
    new_matches: int,
    waiting: int,
    applied: int,
    saved: int,
    suggestions: list[tuple[str, str, str, str]],  # (title, company, location, url)
    quote: Quote,
    site_url: str,
    unsubscribe_url: str,
) -> str:
    greeting = f"Hi {_esc(display_name)}," if display_name else "Hi,"
    rows = "".join(
        _suggestion_row(title, company, location, url)
        for title, company, location, url in suggestions
    )
    suggestions_block = ""
    if suggestions:
        head = f"font-family:{SANS};font-size:12px;font-weight:600;"
        head += f"letter-spacing:0.06em;text-transform:uppercase;color:{ACCENT_TEXT};"
        suggestions_block = (
            '<tr><td style="padding-top:22px;">\n'
            f'  <div style="{head}">Worth a look</div>\n'
            f'  <table width="100%" cellpadding="0" cellspacing="0" '
            f'style="margin-top:6px;">{rows}</table>\n'
            "</td></tr>"
        )

    quote_box = f"border-left:3px solid {ACCENT};background:{ACCENT_SOFT};"
    quote_box += "border-radius:4px;padding:14px 16px;"
    quote_text = f"font-family:{SERIF};font-style:italic;font-size:14px;color:{TEXT};"
    quote_attr = f"font-family:{SANS};font-size:12px;color:{MUTED};margin-top:6px;"
    return _page(
        greeting=greeting,
        intro="Here is your week.",
        rows=f"""<tr><td style="padding:18px 28px 0 28px;">
            <table width="100%" cellpadding="0" cellspacing="0"><tr>
              {_stat(new_matches, "new matches this week")}
              {_stat(waiting, "waiting on a reply")}
            </tr><tr><td colspan="2" style="height:12px;"></td></tr><tr>
              {_stat(applied, "applied this week")}
              {_stat(saved, "saved this week")}
            </tr></table>
          </td></tr>
          <tr><td style="padding:0 28px;">
            <table width="100%" cellpadding="0" cellspacing="0">{suggestions_block}</table>
          </td></tr>
          <tr><td style="padding:22px 28px 0 28px;">
            <div style="{quote_box}">
              <div style="{quote_text}">&ldquo;{_esc(quote.text)}&rdquo;</div>
              <div style="{quote_attr}">{_esc(quote.author)}</div>
            </div>
          </td></tr>""",
        link=site_url,
        link_label="Open StEP1",
        unsubscribe_url=unsubscribe_url,
    )


def _page(
    *, greeting: str, intro: str, rows: str, link: str, link_label: str, unsubscribe_url: str
) -> str:
    """The card both emails share. `rows` and `greeting` are already escaped."""
    cta = f"display:inline-block;font-family:{SANS};font-size:14px;font-weight:600;"
    cta += f"color:#ffffff;background:{ACCENT};border-radius:4px;"
    cta += "padding:10px 18px;text-decoration:none;"
    card = f"max-width:560px;width:100%;background:{SURFACE};"
    card += f"border:1px solid {BORDER};border-radius:4px;"

    return f"""<!doctype html>
<html>
  <body style="margin:0;padding:0;background:{BG};">
    <table width="100%" cellpadding="0" cellspacing="0" style="background:{BG};">
      <tr><td align="center" style="padding:28px 16px;">
        <table width="560" cellpadding="0" cellspacing="0" style="{card}">
          <tr><td style="padding:24px 28px 0 28px;">
            <div style="font-family:{SANS};font-size:17px;font-weight:600;color:{TEXT};">
              St<span style="color:{ACCENT};">EP</span>1
            </div>
            <p style="{_BODY}margin:18px 0 0 0;">{greeting}</p>
            <p style="{_MUTED_BODY}margin:4px 0 0 0;">{_esc(intro)}</p>
          </td></tr>
          {rows}
          <tr><td style="padding:22px 28px 26px 28px;">
            <a href="{_esc(link)}" style="{cta}">{_esc(link_label)}</a>
          </td></tr>
        </table>
        <table width="560" cellpadding="0" cellspacing="0" style="max-width:560px;width:100%;">
          <tr><td style="padding:14px 10px;text-align:center;">
            <span style="{_LABEL}">You turned on email from StEP1. </span>
            <a href="{_esc(unsubscribe_url)}" style="{_LABEL}text-decoration:underline;">
              Unsubscribe</a>
          </td></tr>
        </table>
      </td></tr>
    </table>
  </body>
</html>"""


def build_text(
    *,
    display_name: str | None,
    new_matches: int,
    waiting: int,
    applied: int,
    saved: int,
    suggestions: list[tuple[str, str, str, str]],
    quote: Quote,
    site_url: str,
    unsubscribe_url: str,
) -> str:
    greeting = f"Hi {display_name}," if display_name else "Hi,"
    lines = [
        greeting,
        "",
        "Here is your week on StEP1.",
        "",
        f"New matches this week: {new_matches}",
        f"Waiting on a reply: {waiting}",
        f"Applied this week: {applied}",
        f"Saved this week: {saved}",
    ]
    if suggestions:
        lines += ["", "Worth a look:"]
        lines += [f"- {title} at {company} ({url})" for title, company, _loc, url in suggestions]
    lines += [
        "",
        f'"{quote.text}"',
        f"  {quote.author}",
        "",
        f"Open StEP1: {site_url}",
        "",
        f"You turned on email from StEP1. Unsubscribe: {unsubscribe_url}",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# The ghost notice
# --------------------------------------------------------------------------- #

_LATE_REPLY = "If one of them does write back, you can still record it on its timeline."


def ghost_subject(applications: list[tuple[str, str]], days: int) -> str:
    if len(applications) == 1:
        # A company name comes from a public list: keep it to one header line.
        company = " ".join(applications[0][1].split())
        return f"{company}: closed after {days} days with no reply"
    return f"{len(applications)} applications closed after {days} days with no reply"


def _ghost_intro(days: int) -> str:
    return f"No response after {days} days. Logged automatically. Nothing you did."


def build_ghost_html(
    *,
    display_name: str | None,
    applications: list[tuple[str, str]],  # (title, company)
    days: int,
    site_url: str,
    unsubscribe_url: str,
) -> str:
    cell = f"padding:10px 0;border-bottom:1px solid {BORDER};"
    rows = "".join(
        f'<tr><td style="{cell}"><div style="{_BODY}font-weight:600;">{_esc(title)}</div>'
        f'<div style="{_LABEL}margin-top:2px;">{_esc(company)}</div></td></tr>\n'
        for title, company in applications
    )
    return _page(
        greeting=f"Hi {_esc(display_name)}," if display_name else "Hi,",
        intro=_ghost_intro(days),
        rows=f"""<tr><td style="padding:14px 28px 0 28px;">
            <table width="100%" cellpadding="0" cellspacing="0">{rows}</table>
            <p style="{_MUTED_BODY}margin:14px 0 0 0;">{_LATE_REPLY}</p>
          </td></tr>""",
        link=f"{site_url}/applications",
        link_label="See your applications",
        unsubscribe_url=unsubscribe_url,
    )


def build_ghost_text(
    *,
    display_name: str | None,
    applications: list[tuple[str, str]],
    days: int,
    site_url: str,
    unsubscribe_url: str,
) -> str:
    return "\n".join(
        [
            f"Hi {display_name}," if display_name else "Hi,",
            "",
            _ghost_intro(days),
            "",
            *(f"- {title} at {company}" for title, company in applications),
            "",
            _LATE_REPLY,
            "",
            f"See your applications: {site_url}/applications",
            "",
            f"You turned on email from StEP1. Unsubscribe: {unsubscribe_url}",
        ]
    )


def unsubscribe_url(token: str) -> str:
    return f"{config.PUBLIC_API_BASE}/unsubscribe/digest?token={token}"
