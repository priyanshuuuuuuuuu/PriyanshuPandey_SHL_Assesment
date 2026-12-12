"""Check the structured-output boundary without sending model requests."""

import json

from app.catalog import Catalog, SHORTLIST_MARKER
from app.schemas import Message
from test_service import agent_for, product_id


async def test_planner_gets_the_complete_inventory_and_selector_gets_a_bounded_id_enum():
    catalog = Catalog()
    pid = product_id(catalog, "Docker (New)")
    agent, gateway = agent_for(catalog,
        {"action": "recommend", "queries": ["Docker"], "named_products": [pid]},
        {"reply": "Docker (New)", "assessment_ids": [pid]})
    result = await agent.chat([Message(role="user", content="Assess Docker knowledge")])
    payload = json.loads(gateway.requests[0]["messages"][1]["content"])
    assert len(payload["catalog_inventory"]) == len(catalog.items)
    assert {row[0] for row in payload["catalog_inventory"]} == set(catalog.by_id)
    for request in gateway.requests:
        assert request["response_format"]["type"] == "json_schema"
        assert request["response_format"]["json_schema"]["strict"]
    selector = gateway.requests[1]
    evidence = json.loads(selector["messages"][1]["content"])["candidates"]
    ids = selector["response_format"]["json_schema"]["schema"]["properties"]["assessment_ids"]
    assert set(ids["items"]["enum"]) == {item["entity_id"] for item in evidence}
    assert ids["maxItems"] == 10
    assert result.recommendations[0].url in catalog.by_url


def test_reports_are_identified_without_reclassifying_questionnaires():
    catalog = Catalog()
    questionnaire = product_id(catalog, "Occupational Personality Questionnaire OPQ32r")
    report = product_id(catalog, "OPQ Leadership Report")
    assert catalog.product_kind(questionnaire) == "assessment"
    assert catalog.product_kind(report) == "report"
    assert catalog.evidence(report)["product_kind"] == "report"


async def test_full_shortlist_is_preserved_in_history_even_when_reply_mentions_alternatives():
    catalog = Catalog()
    docker = product_id(catalog, "Docker (New)")
    sql = product_id(catalog, "SQL (New)")
    agent, _ = agent_for(catalog,
        {"action": "recommend", "queries": ["Docker", "SQL"], "named_products": [docker, sql]},
        {"reply": "Docker (New) and SQL (New) fit; Java 8 (New) is an unselected alternative.",
         "assessment_ids": [docker, sql]})
    result = await agent.chat([Message(role="user", content="Assess Docker and SQL")])
    assert catalog.mentioned(result.reply) == [docker, sql]
    assert SHORTLIST_MARKER in result.reply
