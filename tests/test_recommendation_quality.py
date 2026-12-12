"""Regression tests for matching, coverage, history, and Recall@5 arithmetic."""

import pytest

from app.agent import SHORTLIST_MARKER
from app.catalog import Catalog
from app.retrieval import Retriever
from app.schemas import Message
from scripts.evaluate import recall_at_k
from test_service import agent_for, product_id


@pytest.fixture
def catalog():
    return Catalog()


def test_aliases_distinguish_tests_from_reports(catalog):
    assert catalog.by_id[catalog.resolve("OPQ")[0]]["name"] == "Occupational Personality Questionnaire OPQ32r"
    assert catalog.by_id[catalog.resolve("Verify G+")[0]]["name"] == "SHL Verify Interactive G+"
    report = catalog.resolve("OPQ Leadership Report")[0]
    assert catalog.kind(report) == "report"
    assert catalog.resolve("OPQ")[0] in catalog.dependencies(report)


@pytest.mark.parametrize("query,expected", [
    ("SQL relational database", "SQL (New)"),
    ("Oracle PL/SQL", "Oracle PL/SQL (New)"),
    ("Python", "Python (New)"),
])
def test_direct_skill_matching_is_not_tied_to_a_sample_persona(catalog, query, expected):
    retriever = Retriever(catalog)
    assert catalog.by_id[retriever.lexical(query)[0]]["name"] == expected


async def test_each_need_keeps_candidates_when_global_fusion_favors_one(catalog, monkeypatch):
    retriever = Retriever(catalog)
    ids = [pid for pid in catalog.by_id if catalog.kind(pid) == "assessment"][:5]
    monkeypatch.setattr(retriever, "lexical", lambda query: ids[:4] if query == "first need" else [ids[0], ids[4]])
    results = await retriever.search(["first need", "second need"], limit=4)
    assert ids[4] in results


async def test_add_simulation_preserves_existing_knowledge_test(catalog):
    knowledge = product_id(catalog, "MS Excel (New)")
    simulation = product_id(catalog, "Microsoft Excel 365 (New)")
    agent, _ = agent_for(catalog,
        {"action": "refine", "queries": ["Excel simulation"]},
        {"reply": "Added the Excel simulation.", "assessment_ids": [simulation]})
    history = [Message(role="user", content="Assess Excel knowledge"),
               Message(role="assistant", content="Existing screen." + SHORTLIST_MARKER + "- MS Excel (New)"),
               Message(role="user", content="Add a simulation")]
    result = await agent.chat(history)
    assert {item.name for item in result.recommendations} == {
        catalog.by_id[knowledge]["name"], catalog.by_id[simulation]["name"]}


async def test_comparison_does_not_replace_the_existing_shortlist(catalog):
    java = product_id(catalog, "Core Java (Advanced Level) (New)")
    opq = product_id(catalog, "Occupational Personality Questionnaire OPQ32r")
    gsa = product_id(catalog, "Global Skills Assessment")
    agent, _ = agent_for(catalog,
        {"action": "compare", "named_products": [opq, gsa], "queries": ["OPQ GSA"]},
        {"reply": "OPQ concerns personality; GSA concerns skills.", "assessment_ids": [opq, gsa]})
    result = await agent.chat([
        Message(role="assistant", content="Unselected alternative: SQL (New)." + SHORTLIST_MARKER +
                "- Core Java (Advanced Level) (New)"),
        Message(role="user", content="Compare OPQ with GSA")])
    assert [rec.name for rec in result.recommendations] == [catalog.by_id[java]["name"]]


async def test_confirmation_uses_the_exact_prior_list_without_reselecting(catalog):
    agent, gateway = agent_for(catalog, {"action": "confirm"})
    result = await agent.chat([
        Message(role="assistant", content="Not selected: SQL (New)." + SHORTLIST_MARKER + "- Docker (New)"),
        Message(role="user", content="Confirmed, keep it")])
    assert [rec.name for rec in result.recommendations] == ["Docker (New)"]
    assert result.end_of_conversation
    assert len(gateway.requests) == 1


async def test_explicit_replacement_can_remove_previous_items(catalog):
    docker = product_id(catalog, "Docker (New)")
    agent, _ = agent_for(catalog,
        {"action": "refine", "replace_previous": True, "queries": ["Docker"]},
        {"reply": "Replaced the shortlist with Docker.", "assessment_ids": [docker]})
    result = await agent.chat([
        Message(role="assistant", content="Previous shortlist." + SHORTLIST_MARKER + "- SQL (New)"),
        Message(role="user", content="Replace the entire list with Docker only")])
    assert [rec.name for rec in result.recommendations] == ["Docker (New)"]


def test_recall_uses_expected_count_and_only_first_five_positions():
    assert recall_at_k(["a", "b", "c", "d"], ["a", "x", "b", "c", "y"]) == 0.75
    assert recall_at_k(["a", "b"], ["a", "a", "x", "y", "z", "b"]) == 0.5
    assert recall_at_k(list("abcdefg"), list("abcdefg")) == 5 / 7
