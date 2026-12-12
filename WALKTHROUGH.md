# Code walkthrough for the interview

## 1. Validate at the API boundary

Read `app/schemas.py`, then the routes in `app/main.py`.
FastAPI converts JSON into a `ChatRequest`. Pydantic rejects malformed input before
expensive model calls. Histories must be nonempty, contain user/assistant roles,
and end with a user message. We do not reject long histories. The response model
documents and enforces the evaluator's exact fields.

Explain: "Validation keeps bad requests away from model logic and gives every
successful response a predictable structure."

## 2. Make the catalog authoritative

`app/catalog.py` loads the unmodified JSON into ID and URL lookup dictionaries.
`document()` formats searchable product records. `recommendation()` supplies the
official name, URL, and all test codes derived from the product's categories.
Missing metadata is unknown, never an invented duration or language.

Explain: "The model chooses IDs; application code supplies official identities."

## 3. Retrieve by words and meaning

In `app/retrieval.py`, BM25 scores term matches while accounting for how common
words are and document length. Repeating product names increases their influence.
Aliases expand abbreviations. Embeddings represent meaning as vectors; the gateway
generates them and embedded Chroma stores/searches them locally. We provide vectors
explicitly so Chroma never downloads a default embedding model.

Raw BM25 scores and vector distances have different scales. Reciprocal rank fusion
adds `1 / (60 + rank)` from each result list instead. Separate search queries cover
distinct user needs. Named products and earlier selections are pinned as evidence
candidates; being a candidate does not automatically make a product recommended.

Explain: "Keyword search handles exact technologies; semantic search handles
implied needs. Rank fusion combines them without calibrating raw score scales."

## 4. Reconstruct conversation context

`app/agent.py` sends the full history to the planner, which returns a typed `Plan`.
For "Java and REST" followed by "drop REST; add Docker", it should retain Java,
exclude REST, and add Docker. Searching only the last message loses Java; searching
all historical words without interpreting edits can reintroduce REST.

The plan includes an action, current requirements, search queries, exclusions,
previous IDs, and explicitly named products. No session database exists. Every
request reconstructs these values from history. Canonical names in assistant replies
help recover selections because the API history carries plain text, not structured
recommendation arrays. Prompts are readable in `app/prompts.py`.

## 5. Select from evidence and validate output

Python filters explicit exclusions before the selector receives catalog records.
The selector chooses IDs and explains catalog-supported differences. Instructions
distinguish knowledge tests, simulations, questionnaires, and reporting outputs.

The output guard rejects IDs outside the candidate set, deduplicates selections,
removes model-written links from prose, and constructs canonical recommendations.
An invalid ID fails closed instead of leaving prose that describes a silently
modified shortlist. Valid IDs still do not prove suitability or factual accuracy
of every explanation; live grounding tests remain necessary.

## 6. Bound failures and latency

The SDK has no automatic retries. Individual calls have timeouts and the whole
workflow has a 26-second deadline. Provider/schema failures return a valid response
without an unverified shortlist. Startup never waits for the model gateway. A missing
index builds in the background while BM25 and health remain available. Catalog/index
data is shared; user conversation data is not stored.

## 7. Explain the evidence honestly

Offline tests simulate model output and verify application control flow/guards.
Candidate recall measures whether expected products enter the retrieval pool; it
is not the final recommendation score. Live replay measures final Recall@5, URL
validity, and latency using fixed public user turns, rather than SHL's adaptive user.

Recall@5 = relevant products in the first five / all relevant products. If seven
products are relevant, the maximum is 5/7. Do not confuse Recall@5 with precision.

SHL credentials now enable live evaluation and the generated semantic index. The
planner uses only IDs/names already mentioned in history, since sending all product
names triggered gateway 403 responses. Catalog retrieval still covers every record.
JSON mode and an explicit reply word limit reduce malformed model responses.

The optional Streamlit frontend calls the same API and sends the full conversation.
Its session history is client-facing UI state, separate from the stateless backend.
The required Docker check still needs a Docker-capable machine.
