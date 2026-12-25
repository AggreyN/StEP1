"""The assistant cannot reach another person's data.

Two layers, both tested: no tool can even express "someone else" (no schema
names a person, and run() refuses undeclared arguments), and the one id the
model does choose, an application id, is looked up as the caller's own.
"""

from __future__ import annotations

import json

import pytest

from app.services import chat_tools, postings
from tests.conftest import ALPHA_NOTE, fenced_json
from tests.conftest import run_tool as run

PERSONAL = ("user", "email", "account", "owner", "person")


def _without_role_keys(node):
    """The schema minus the role filter's enum. Role keys are fixed strings
    of ours, and one ("accounting_audit_tax") happens to contain "account";
    everything else, including every property name, is still checked."""
    if isinstance(node, dict):
        return {
            k: _without_role_keys(v)
            for k, v in node.items()
            if not (k == "enum" and set(v) <= postings.FILTERABLE_ROLES)
        }
    if isinstance(node, list):
        return [_without_role_keys(v) for v in node]
    return node


def test_no_tool_schema_can_name_a_person():
    for tool in chat_tools.TOOLS.values():
        schema = json.dumps(_without_role_keys(tool.schema)).lower()
        for word in PERSONAL:
            assert word not in schema, f"{tool.name}'s schema mentions {word!r}"


def test_someone_elses_application_is_not_found_like_a_missing_one(db, two):
    theirs, ok_theirs = run(db, two.b_id, "get_application", {"application_id": two.a_app})
    missing, ok_missing = run(db, two.b_id, "get_application", {"application_id": 999_999})
    assert not ok_theirs and not ok_missing
    assert theirs == missing == {"error": "No application with that id."}


VALID = {
    "get_profile": {},
    "list_applications": {},
    "list_saved": {},
    "search_feed": {},
    "get_board_stats": {},
    "list_top_employers": {},
}


@pytest.mark.parametrize("name", sorted(chat_tools.TOOLS))
def test_nothing_of_a_reaches_b_through_any_tool(db, two, name):
    args = VALID.get(name, {"application_id": two.a_app})
    text, _ = chat_tools.run(db, two.b_id, name, args)
    assert ALPHA_NOTE not in text and "alpha@example.com" not in text
    if name == "list_applications":
        ids = [a["application_id"] for a in fenced_json(text)["applications"]]
        assert ids == [two.b_app]


def test_every_tool_is_covered_here():
    assert set(VALID) | {"get_application"} == set(chat_tools.TOOLS)
