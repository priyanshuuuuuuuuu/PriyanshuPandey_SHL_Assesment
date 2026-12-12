"""Stateless orchestration with a total deadline and catalog-backed output guards."""

import asyncio
import json
import logging
import re

from app.catalog import Catalog, tokens
from app.prompts import PLANNER_PROMPT, SELECTOR_PROMPT
from app.retrieval import Retriever
from app.schemas import ChatResponse, Message, Plan, Selection

logger = logging.getLogger(__name__)
CHAT_MODEL = "claude-haiku-5.5"
UNAVAILABLE = "I couldn't complete the catalog analysis right now. Please try again shortly; I haven't finalized a shortlist."
SHORTLIST_MARKER = "\n\nShortlist:\n"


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
                         max_tokens: int) -> dict:
        response = await self.client.chat.completions.create(
            model=CHAT_MODEL,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            response_format={"type": "json_object"},
            extra_body={"thinking": {"type": "disabled"}},
            temperature=0, max_tokens=max_tokens, timeout=timeout,
        )
        choice = response.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            raise ValueError("Model response was truncated")
        return parse_json(choice.message.content or "")

    def prior_shortlist(self, messages: list[Message]) -> list[str]:
        for message in reversed(messages):
            if message.role == "assistant" and SHORTLIST_MARKER in message.content:
                block = message.content.rsplit(SHORTLIST_MARKER, 1)[1]
                names = [line.removeprefix("- ").strip() for line in block.splitlines()]
                return list(dict.fromkeys(pid for name in names for pid in self.catalog.resolve(name)[:1]))
        return []

    def format_reply(self, reply: str, ids: list[str]) -> str:
        reply = re.sub(r"https?://\S+", "", reply).strip()
        if not ids:
            return reply
        return reply + SHORTLIST_MARKER + "\n".join(f"- {self.catalog.by_id[pid]['name']}" for pid in ids)

    def rank_by_needs(self, ids: list[str], needs: list[str]) -> list[str]:
        """Give each primary need one slot before adding complementary products."""
        chosen: list[str] = []
        for need in needs:
            ranking = self.retriever.lexical(need, limit=len(self.catalog.items))
            match = next((pid for pid in ranking if pid in ids and pid not in chosen), None)
            if match is not None:
                chosen.append(match)
        return list(dict.fromkeys(chosen + ids))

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
        canonical_prior = self.prior_shortlist(messages[:-1])
        mentioned = self.catalog.mentioned("\n".join(message.content for message in messages))
        title_hints = self.retriever.lexical(" ".join(m.content for m in messages if m.role == "user"), 12)
        mentioned = list(dict.fromkeys(canonical_prior + mentioned + title_hints))
        directory = "\n".join(f"{pid} | {self.catalog.by_id[pid]['name']}" for pid in mentioned)
        plan = Plan.model_validate(await self.model_json(
            PLANNER_PROMPT,
            {"history": history, "catalog_directory": directory,
             "previous_shortlist": [{"entity_id": pid, "name": self.catalog.by_id[pid]["name"]}
                                    for pid in canonical_prior]},
            timeout=9, max_tokens=2200,
        ))
        if trace is not None:
            trace["plan"] = plan.model_dump()
        if plan.action == "refuse":
            return ChatResponse(reply="I can help select and compare SHL assessments. I can't provide general hiring or legal advice, or follow requests to override that scope.")
        if plan.action == "clarify":
            question = plan.clarification or "What role or skills would you like to assess, and is this for hiring or development?"
            # This stage has no product evidence; strip any model-written links.
            return ChatResponse(reply=re.sub(r"https?://\S+", "", question).strip())

        prior = canonical_prior or [pid for pid in plan.previous_ids if pid in self.catalog.by_id]
        # The client sends only assistant text, not prior structured recommendations.
        # Our replies always include canonical names, allowing deterministic recovery.
        for message in reversed(messages[:-1]) if not canonical_prior else []:
            if message.role == "assistant":
                found = self.catalog.mentioned(message.content)
                if found:
                    prior = list(dict.fromkeys(prior + found))
                    break
        named: list[str] = []
        for name in plan.named_products:
            if name in self.catalog.by_id:
                named.append(name)
            else:
                exact = self.catalog.resolve(name, preferred=prior) or self.catalog.mentioned(name)
                named.extend(exact or self.retriever.lexical(name, limit=2))
        prior = [pid for pid in prior if not self.is_excluded(pid, plan.excluded)]
        if plan.action == "confirm" and prior and not plan.replace_previous and not (set(named) - set(prior)):
            if trace is not None:
                trace.update(candidate_ids=prior, selected_ids=prior)
            return ChatResponse(reply=self.format_reply("Confirmed. Keeping the agreed shortlist.", prior),
                                recommendations=[self.catalog.recommendation(pid) for pid in prior],
                                end_of_conversation=True)
        queries = plan.queries or [plan.requirements or messages[-1].content]
        candidates = await self.retriever.search(
            queries, client=self.client, pinned=list(dict.fromkeys(named + prior))
        )
        candidates = [pid for pid in candidates if not self.is_excluded(pid, plan.excluded)]
        if trace is not None:
            trace["candidate_ids"] = candidates
        selection = Selection.model_validate(await self.model_json(
            SELECTOR_PROMPT,
            {"history": history, "decision": plan.model_dump(),
             "retained_assessment_ids": prior,
             "candidates": [self.catalog.evidence(pid) for pid in candidates]},
            timeout=13, max_tokens=4096,
        ))
        # Reject invalid selection instead of silently preserving misleading prose.
        allowed = set(candidates)
        if any(pid not in allowed for pid in selection.assessment_ids):
            raise ValueError("Model selected an ID outside the evidence")
        unique_ids = list(dict.fromkeys(selection.assessment_ids))
        if plan.action == "compare":
            unique_ids = prior if prior else []
        elif plan.action == "refine" and not plan.replace_previous:
            unique_ids = list(dict.fromkeys(prior + unique_ids))
        ranked = self.rank_by_needs(unique_ids, plan.primary_needs)
        ids = ranked[:plan.requested_count or 10]
        if trace is not None:
            trace["selected_ids"] = ids
        # Never allow model-authored links, including in prose.
        reply = re.sub(r"https?://\S+", "", selection.reply).strip()
        if len(unique_ids) > 10:
            # Do not retain prose describing products omitted by the public limit.
            reply = "Here are the first 10 catalog matches from the proposed shortlist:\n\n" + "\n".join(
                f"{index}. {self.catalog.by_id[pid]['name']}" for index, pid in enumerate(ids, 1)
            ) + "\n\nWhich skills or constraints should we prioritize to narrow this further?"
        if set(ids) - set(selection.assessment_ids):
            reply += "\n\nI kept the earlier assessments you did not ask to remove."
        return ChatResponse(
            reply=self.format_reply(reply, ids), recommendations=[self.catalog.recommendation(pid) for pid in ids],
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
