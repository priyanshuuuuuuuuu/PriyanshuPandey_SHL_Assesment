"""Exercise the chat UI with simulated HTTP responses, without model charges."""

import httpx
import pytest

from app.catalog import ROOT

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest


def test_frontend_sends_full_history_and_renders_recommendations(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json={"status": "ok"}))
    requests = []

    def post(url, **kwargs):
        requests.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "reply": "Docker (New) fits this requirement.",
            "recommendations": [{"name": "Docker (New)", "test_type": "K",
                                 "url": "https://www.shl.com/products/product-catalog/view/docker-new/"}],
            "end_of_conversation": False,
        })

    monkeypatch.setattr(httpx, "post", post)
    ui = AppTest.from_file(str(ROOT / "frontend" / "chat.py")).run(timeout=15)
    assert not ui.exception
    ui.chat_input[0].set_value("Assess Docker skills").run(timeout=15)
    assert not ui.exception
    assert len(ui.session_state["messages"]) == 2
    assert ui.session_state["messages"][1]["recommendations"][0]["name"] == "Docker (New)"
    ui.chat_input[0].set_value("Add Kubernetes").run(timeout=15)
    assert not ui.exception
    assert len(requests[1]["messages"]) == 3
    assert all(set(message) == {"role", "content"} for message in requests[1]["messages"])
    ui.button[0].click().run(timeout=15)
    assert ui.session_state["messages"] == []


def test_frontend_disables_input_when_api_is_unavailable(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("unreachable")
    monkeypatch.setattr(httpx, "get", fail)
    ui = AppTest.from_file(str(ROOT / "frontend" / "chat.py")).run(timeout=15)
    assert not ui.exception
    assert ui.chat_input[0].disabled
