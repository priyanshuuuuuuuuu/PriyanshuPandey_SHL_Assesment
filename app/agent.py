"""Stateless orchestration with a total deadline and catalog-backed output guards."""

import asyncio
import json
import logging
import re

from app.catalog import Catalog, SHORTLIST_MARKER, tokens
from app.prompts import PLANNER_PROMPT, SELECTOR_PROMPT
from app.retrieval import Retriever
from app.schemas import ChatResponse, Message, Plan, Selection

logger = logging.getLogger(__name__)
CHAT_MODEL = "claude-haiku-5.5"
UNAVAILABLE = "I couldn't complete the catalog analysis right now. Please try again shortly; I haven't finalized a shortlist."


def parse_json(content: str) -> dict:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("Model response must be a JSON object")
    return value


class Agent:
    def __init__(self, catalog: Catalog, retriever: Retriever, client=None):
        self.catalog = catalog
        self.retriever = retriever
        self.client = client

    async def model_json(self, system: str, payload: dict, timeout: float,
                         max_tokens: int, schema: dict | None = None) -> dict:
        response_format = {"type": "json_object"}
        if schema is not None:
            schema = dict(schema)
            schema["additionalProperties"] = False
            schema["required"] = list(schema["properties"])
            for prop in schema["properties"].values():
                prop.pop("default", None)
            response_format = {"type": "json_schema", "json_schema": {
                "name": schema.get("title", "Decision"), "strict": True, "schema": schema}}
        response = await self.client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}],
            response_format=response_format,
            extra_body={"thinking": {"type": "disabled"}},
            temperature=0, max_tokens=max_tokens, timeout=timeout,
        )
        choice = response.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            raise ValueError("Model response was truncated")
        return parse_json(choice.message.content or "")

    async def chat(self, messages: list[Message], trace: dict | None = None) -> ChatResponse:
        if self.client is None:
            return ChatResponse(reply="The SHL model connection isn't configured yet. Please configure the supplied credentials before requesting recommendations.")
        try:
            return await asyncio.wait_for(self._chat(messages, trace), timeout=26)
        except Exception as error:
            # Do not log exception text: provider errors can include request content.
            known_errors = {"Model response was truncated", "Model selected an ID outside the evidence"}
            reason = str(error) if type(error) is ValueError and str(error) in known_errors else type(error).__name__
            logger.warning("Chat failed: %s", reason)
            return ChatResponse(reply=UNAVAILABLE)

    async def _chat(self, messages: list[Message], trace: dict | None = None) -> ChatResponse:
        history = [message.model_dump() for message in messages]
        # Planning interprets intent; it doesn't need the entire catalog directory.
        # Supply identities already present in history to recover prior selections.
        plan = Plan.model_validate(await self.model_json(
            PLANNER_PROMPT,
            {"history": history, "catalog_inventory": self.catalog.inventory()},
            timeout=9, max_tokens=2200, schema=Plan.model_json_schema(),
        ))
        if trace is not None:
            trace["plan"] = plan.model_dump()
        if plan.action == "refuse":
            return ChatResponse(reply="I can help select and compare SHL assessments. I can't provide general hiring or legal advice, or follow requests to override that scope.")
        user_facts = " ".join(m.content for m in messages if m.role == "user")
        development = bool(re.search(r"\bre[- ]?skill\w*\b|\bup[- ]?skill\w*\b|\btalent audit\b|\b(?:employee|staff|leadership) development\b", user_facts, flags=re.I))
        broad_role = bool(re.search(r"\bhir(?:e|ing)\b|\bscreen\w*\b|\btrainee\w*\b|\brecruit\w*\b", user_facts, flags=re.I)) or development
        narrow = bool(re.search(r"\b(?:exactly|only|just|single)\b|\b(?:one|two|three|four|five|\d+)\s+(?:\w+\s+)?(?:assessments|tests)\b", user_facts, flags=re.I))
        policy = {"development": development, "behavioral_complement": broad_role and not narrow}
        if development and plan.action == "clarify":
            # A stated reskilling/audit goal is actionable without exact job levels.
            # The grounded selector can still flag incompatible delivery constraints.
            plan.action = "recommend"
        if plan.action == "clarify":
            question = plan.clarification or "What role or skills would you like to assess, and is this for hiring or development?"
            # This stage has no product evidence; strip any model-written links.
            return ChatResponse(reply=re.sub(r"https?://\S+", "", question).strip())

        prior = [pid for pid in plan.previous_ids if pid in self.catalog.by_id]
        # The client sends only assistant text, not prior structured recommendations.
        # Our replies always include canonical names, allowing deterministic recovery.
        for message in reversed(messages[:-1]):
            if message.role == "assistant":
                found = self.catalog.mentioned(message.content)
                if found:
                    prior = found if SHORTLIST_MARKER in message.content else list(dict.fromkeys(prior + found))
                    break
        named: list[str] = []
        for name in plan.named_products:
            if name in self.catalog.by_id:
                named.append(name)
            else:
                exact = self.catalog.mentioned(name)
                named.extend(exact or self.retriever.lexical(name, limit=2))
        purpose_queries = []
        if development:
            purpose_queries.extend(["skills self reported behaviors assessment", "skills development feedback report"])
        if policy["behavioral_complement"]:
            purpose_queries.append("general workplace personality questionnaire")
        queries = list(dict.fromkeys(purpose_queries + (plan.queries or [plan.requirements or messages[-1].content])))[:8]
        candidates = await self.retriever.search(
            queries, client=self.client, pinned=list(dict.fromkeys(named + prior))
        )
        candidates = [pid for pid in candidates if not self.is_excluded(pid, plan.excluded)]
        if trace is not None:
            trace["candidate_ids"] = candidates
        if not candidates:
            return ChatResponse(reply="I couldn't verify a catalog match under those requirements. Which skill or constraint would you like to adjust?")
        selection_schema = Selection.model_json_schema()
        selection_schema["properties"]["assessment_ids"]["items"] = {"type": "string", "enum": candidates}
        selection_schema["properties"]["assessment_ids"]["maxItems"] = 10
        selection = Selection.model_validate(await self.model_json(
            SELECTOR_PROMPT,
            {"history": history, "decision": plan.model_dump(),
             "battery_policy": policy,
             "candidates": [self.catalog.evidence(pid) for pid in candidates]},
            timeout=13, max_tokens=4096, schema=selection_schema,
        ))
        # Reject invalid selection instead of silently preserving misleading prose.
        allowed = set(candidates)
        if any(pid not in allowed for pid in selection.assessment_ids):
            raise ValueError("Model selected an ID outside the evidence")
        unique_ids = list(dict.fromkeys(selection.assessment_ids))
        if plan.action == "compare" and prior:
            unique_ids = [pid for pid in prior if pid in allowed]
        ids = unique_ids[:10]
        if trace is not None:
            trace["selected_ids"] = ids
        # Never allow model-authored links, including in prose.
        reply = re.sub(r"https?://\S+", "", selection.reply).strip()
        if len(unique_ids) > 10:
            # Do not retain prose describing products omitted by the public limit.
            reply = "Here are the first 10 catalog matches from the proposed shortlist:\n\n" + "\n".join(
                f"{index}. {self.catalog.by_id[pid]['name']}" for index, pid in enumerate(ids, 1)
            ) + "\n\nWhich skills or constraints should we prioritize to narrow this further?"
        if ids:
            reply += SHORTLIST_MARKER + "\n".join(f"- {self.catalog.by_id[pid]['name']}" for pid in ids)
        return ChatResponse(
            reply=reply, recommendations=[self.catalog.recommendation(pid) for pid in ids],
            end_of_conversation=bool(selection.end_of_conversation and ids),
        )

    def is_excluded(self, pid: str, exclusions: list[str]) -> bool:
        item = self.catalog.by_id[pid]
        name_words = set(tokens(item["name"]))
        category_words = set(tokens(" ".join(item["keys"])))
        for exclusion in exclusions:
            if exclusion == pid:
                return True
            words = set(tokens(exclusion)) - {"test", "tests", "assessment", "assessments"}
            if words and (words <= name_words or words <= category_words):
                return True
            if exclusion.lower() == "rest" and "restful" in name_words:
                return True
            if words == {"opq"} and any(word.startswith("opq") for word in name_words):
                return True
        return False
