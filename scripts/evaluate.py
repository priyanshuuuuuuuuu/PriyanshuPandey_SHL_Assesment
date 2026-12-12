"""Public-trace retrieval baseline or fixed-user-turn live agent replay.

This is a development diagnostic, not SHL's adaptive simulated-user evaluator.
"""

import argparse
import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from openai import AsyncOpenAI

from app.agent import Agent
from app.catalog import Catalog, ROOT
from app.retrieval import Retriever
from app.schemas import Message


def read_trace(path: Path) -> tuple[list[str], list[str]]:
    text = path.read_text(encoding="utf-8")
    users = []
    for section in text.split("**User**")[1:]:
        block = section.split("**Agent**", 1)[0]
        users.append("\n".join(line[1:].strip() for line in block.splitlines() if line.startswith(">")))
    # Relevant assessments are the final shortlist, not every historical suggestion.
    last_agent = text.rsplit("**Agent**", 1)[-1]
    target = list(dict.fromkeys(re.findall(r"<(https://[^>]+)>", last_agent)))
    return users, target


def recall_at_k(expected: list[str], actual: list[str], k: int = 5) -> float:
    relevant = set(expected)
    return len(relevant & set(actual[:k])) / len(relevant) if relevant else 0.0


async def evaluate(mode: str, cases: list[str] | None = None) -> dict:
    catalog = Catalog()
    retriever = Retriever(catalog)
    client = None
    if mode == "agent":
        key, base = os.environ.get("OPENAI_API_KEY"), os.environ.get("OPENAI_BASE_URL")
        if not key or not base:
            raise ValueError("Agent evaluation requires OPENAI_API_KEY and OPENAI_BASE_URL")
        client = AsyncOpenAI(api_key=key, base_url=base, max_retries=0)
    agent = Agent(catalog, retriever, client)
    rows = []
    try:
        for path in sorted((ROOT / "sample_cases").glob("C*.md"), key=lambda p: int(p.stem[1:])):
            if cases and path.stem not in cases:
                continue
            users, expected = read_trace(path)
            start = time.monotonic()
            if mode == "retrieval":
                # User text only: expected IDs, sample agent replies, and labels are NOT queries.
                ids = await retriever.search(users, limit=36)
                retrieved = [catalog.by_id[pid]["link"] for pid in ids]
                row = {"case": path.stem, "candidate_recall_at_36": len(set(expected) & set(retrieved)) / len(expected),
                    "lexical_fusion_recall_at_5": recall_at_k(expected, retrieved)}
            else:
                history: list[Message] = []
                turns = []
                for user in users:
                    history.append(Message(role="user", content=user))
                    turn_start = time.monotonic()
                    trace = {}
                    response = await agent.chat(history, trace=trace)
                    seconds = time.monotonic() - turn_start
                    history.append(Message(role="assistant", content=response.reply))
                    turns.append({"user": user, "response": response.model_dump(), "seconds": round(seconds, 3),
                                  "diagnostics": trace})
                retrieved = [rec.url for rec in response.recommendations]
                candidate_urls = list({catalog.by_id[pid]["link"] for turn in turns
                                       for pid in turn["diagnostics"].get("candidate_ids", [])})
                first_shortlist = next(([rec["url"] for rec in turn["response"]["recommendations"]]
                                        for turn in turns if turn["response"]["recommendations"]), [])
                row = {"case": path.stem, "recall_at_5": recall_at_k(expected, retrieved),
                       "first_shortlist_recall_at_5": recall_at_k(expected, first_shortlist),
                       "candidate_union_recall": recall_at_k(expected, candidate_urls, len(candidate_urls)),
                       "missed_products": [catalog.by_url[url]["name"] for url in expected if url not in retrieved[:5]],
                       "fallback_turns": sum("couldn't complete the catalog analysis" in turn["response"]["reply"] for turn in turns),
                       "all_urls_valid": all(url in catalog.by_url for turn in turns for url in
                                             [r["url"] for r in turn["response"]["recommendations"]]),
                       "all_calls_under_30s": all(turn["seconds"] < 30 for turn in turns), "turns": turns}
            row["seconds"] = round(time.monotonic() - start, 3)
            rows.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "turns"}), flush=True)
    finally:
        if client is not None:
            await client.close()
    metric = "recall_at_5" if mode == "agent" else "candidate_recall_at_36"
    return {"mode": mode, "description": "Fixed public user turns; not an adaptive user simulation",
            "mean_" + metric: sum(row[metric] for row in rows) / len(rows), "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["retrieval", "agent"], default="retrieval")
    parser.add_argument("--case", action="append", choices=[f"C{i}" for i in range(1, 11)],
                        help="Replay selected cases; repeat for multiple cases")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "retrieval.json")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        report = asyncio.run(evaluate(args.mode, args.case))
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))
