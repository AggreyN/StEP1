"""Public company facts from Wikidata (CC0), for the nightly enrichment job
(services/company_tiers.py). Ingest path only: nothing here is reachable from
a request. Values land in `companies` and are read back as data.

Two REST calls per company: wbsearchentities finds candidates, wbgetentities
reads their claims.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app import config
from app.sources import base

API = "https://www.wikidata.org/w/api.php"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)

P_EMPLOYEES, P_INDUSTRY, P_POINT_IN_TIME = "P1128", "P452", "P585"
_INT_MAX = 2**31 - 1  # what companies.employee_count holds
# The longest "come back in n seconds" worth waiting out. It is usually 7.
_WAIT_MAX_S = 60


class WikidataError(Exception):
    """An answer that is not an answer: an API error or something not JSON."""


@dataclass(frozen=True)
class Facts:
    qid: str
    employees: int
    industry_qid: str | None


def user_agent() -> str | None:
    """Wikimedia's policy asks automated clients to say who to contact. None
    when WIKIDATA_CONTACT is unset, and then nothing may be fetched."""
    contact = config.WIKIDATA_CONTACT
    return f"StEP1/1.0 ({contact})" if contact else None


def _get(client: httpx.Client, params: dict[str, str]) -> dict:
    params = {"format": "json", **params}
    r = client.get(API, params=params)
    if r.status_code == 429:
        # Asked to slow down: wait as long as it says, once. Waiting on the
        # stop signal, so a shutdown is not held up.
        after = r.headers.get("retry-after", "")
        if after.isdigit() and int(after) <= _WAIT_MAX_S and not base.cancel.wait(int(after) + 1):
            r = client.get(API, params=params)
    r.raise_for_status()
    try:
        body = r.json()
    except ValueError as exc:
        raise WikidataError("the answer was not JSON") from exc
    # The API reports its own errors with a 200. Read as an empty result, one
    # bad night would mark a hundred companies "not on Wikidata" for months.
    if not isinstance(body, dict) or "error" in body:
        code = _map(_map(body).get("error")).get("code", "unexpected answer")
        raise WikidataError(f"Wikidata: {code}")
    return body


def _map(value: Any) -> dict:
    # The API writes an empty map as [], so a missing alias list is a list.
    return value if isinstance(value, dict) else {}


def _value(snak: Any) -> Any:
    return _map(_map(snak).get("datavalue")).get("value")


def _employees(claims: list[dict]) -> int | None:
    """The most recent headcount by its point-in-time qualifier, else the
    first usable one."""
    dated: list[tuple[str, int]] = []
    plain: list[int] = []
    for claim in claims:
        if claim.get("rank") == "deprecated":
            continue
        try:
            n = int(float(_map(_value(claim.get("mainsnak"))).get("amount")))
        except (TypeError, ValueError, OverflowError):
            continue
        if not 0 < n <= _INT_MAX:
            continue
        times = _map(claim.get("qualifiers")).get(P_POINT_IN_TIME) or [None]
        when = _map(_value(times[0])).get("time")
        if when:
            dated.append((when, n))
        else:
            plain.append(n)
    if dated:
        return max(dated)[1]
    return plain[0] if plain else None


def _industry(claims: list[dict]) -> str | None:
    for claim in claims:
        qid = _map(_value(claim.get("mainsnak"))).get("id")
        if qid:
            return qid
    return None


def lookup(
    client: httpx.Client, name: str, norm: str, normalize: Callable[[str], str]
) -> Facts | None:
    """`name` on Wikidata, or None unless a candidate's own label or alias
    normalizes to exactly `norm` AND it has a headcount. The first condition
    stops "Jane Street" matching a street, the second stops us sizing a film
    about a company."""
    found = _get(
        client,
        {
            "action": "wbsearchentities",
            "search": name,
            "language": "en",
            "uselang": "en",
            "type": "item",
            "limit": "7",
        },
    )
    qids = [hit["id"] for hit in found.get("search", [])]
    if not qids:
        return None
    entities = _map(
        _get(
            client,
            {
                "action": "wbgetentities",
                "ids": "|".join(qids),
                "props": "claims|labels|aliases",
                "languages": "en",
            },
        ).get("entities")
    )
    for qid in qids:  # search order is relevance order
        entity = _map(entities.get(qid))
        names = [_map(_map(entity.get("labels")).get("en")).get("value")]
        names += [a.get("value") for a in _map(entity.get("aliases")).get("en", [])]
        if norm not in {normalize(n) for n in names if n}:
            continue
        claims = _map(entity.get("claims"))
        employees = _employees(claims.get(P_EMPLOYEES, []))
        if employees is not None:
            return Facts(qid, employees, _industry(claims.get(P_INDUSTRY, [])))
    return None


def labels_for(client: httpx.Client, qids: list[str]) -> dict[str, str]:
    """English labels for industry ids, 50 to a call (the API's limit)."""
    out: dict[str, str] = {}
    for i in range(0, len(qids), 50):
        body = _get(
            client,
            {
                "action": "wbgetentities",
                "ids": "|".join(qids[i : i + 50]),
                "props": "labels",
                "languages": "en",
            },
        )
        for qid, entity in _map(body.get("entities")).items():
            label = _map(_map(_map(entity).get("labels")).get("en")).get("value")
            if label:
                out[qid] = label[:120]
    return out
