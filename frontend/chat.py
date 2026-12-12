"""Local chat UI: keeps display history in the browser session, not the API."""

import sys
from pathlib import Path

import httpx
import streamlit as st
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.schemas import ChatResponse

st.set_page_config(page_title="SHL Assessment Finder", page_icon="💬", layout="centered")
st.title("SHL Assessment Finder")
st.caption("Describe the role and skills you want to assess. Refine your shortlist or compare assessments as you go.")

if "messages" not in st.session_state:
    st.session_state.messages = []

with st.sidebar:
    st.header("Your conversation")
    backend = st.text_input("API address", value="http://127.0.0.1:8001").rstrip("/")
    try:
        health = httpx.get(backend + "/health", timeout=2)
        connected = health.status_code == 200 and health.json().get("status") == "ok"
    except (httpx.HTTPError, ValueError):
        connected = False
    if connected:
        st.success("API connected")
    else:
        st.warning("API unavailable. Start the backend first.")
    if st.button("New conversation", use_container_width=True):
        st.session_state.messages = []
        st.rerun()
    st.markdown("**Try asking**")
    st.caption("I'm hiring a senior Java developer who uses Spring and SQL.")
    st.caption("Add a personality assessment. Remove the SQL test.")
    st.caption("What is the difference between OPQ and GSA?")


def render_message(message: dict):
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        for number, item in enumerate(message.get("recommendations", []), start=1):
            with st.container(border=True):
                st.markdown(f"**{number}. {item['name']}**")
                st.caption(f"Assessment type: {item['test_type']}")
                st.link_button("View assessment", item["url"])
        if message.get("end_of_conversation"):
            st.caption("Shortlist confirmed. You can still ask for changes.")


for message in st.session_state.messages:
    render_message(message)

prompt = st.chat_input("Tell me what you need to assess…", disabled=not connected)
if prompt:
    user_message = {"role": "user", "content": prompt}
    render_message(user_message)
    # Send only the fields allowed in the stateless API's conversation contract.
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages]
    try:
        with st.spinner("Searching the SHL catalog…"):
            response = httpx.post(backend + "/chat", json={"messages": history + [user_message]}, timeout=29)
            response.raise_for_status()
            result = ChatResponse.model_validate(response.json())
    except (httpx.HTTPError, ValidationError, ValueError):
        st.error("The agent couldn't reply. Check the API connection and try again. Your previous conversation is saved.")
    else:
        assistant = {"role": "assistant", "content": result.reply,
                     "recommendations": [r.model_dump() for r in result.recommendations],
                     "end_of_conversation": result.end_of_conversation}
        st.session_state.messages.extend([user_message, assistant])
        render_message(assistant)
