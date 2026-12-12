# Approach

## Architecture

The service selects, refines, and compares SHL Individual Test Solutions using
Python, FastAPI, Pydantic, and an explicit two-step LLM workflow. A finite workflow
makes latency and failure handling easier to inspect than an unrestricted agent loop.

Each request contains the full conversation. The first model call reconstructs
current requirements, priorities, exclusions, previous selections, and next action:
clarify, recommend, refine, compare, refuse, or confirm. Later user corrections
take precedence. The second call selects from retrieved evidence and writes a reply.
No conversation state is stored. Canonical product names appear in replies so
future requests can reconstruct a shortlist from plain-text assistant history.

## Catalog and retrieval

The unmodified starter JSON contains 377 unique product IDs and URLs. Each product
is one document containing its name, description, categories, job levels, languages,
and duration. Missing metadata stays unknown. The short descriptions do not need
chunking, which would separate useful product attributes.

BM25 provides local exact-term retrieval. Product names are repeated to increase
their influence. A vocabulary alias map handles abbreviations such as OPQ, GSA,
SJT, and AWS; it does not map sample personas to expected shortlists.

When available, embedded Chroma adds semantic retrieval using only
`text-embedding-3-small` through the supplied gateway, at 512 dimensions. The index
stores the exact embedded documents and model/dimension metadata. Telemetry and
Chroma's default embedder are disabled. The rebuild script is included. Focused
queries cover separate needs. Reciprocal rank fusion combines lexical and semantic
rankings; named products and prior selections remain evidence candidates. The
selector sees at most 36 products and prioritizes primary needs in the first five.

Without an index, BM25 operates immediately. With credentials, a background startup
task builds the index and enables hybrid retrieval. Health never depends on gateway
availability. There are no runtime model downloads or web scraping.

## Grounding and reliability

The planner sees the conversation and IDs/names already mentioned in it; the
selector sees full retrieved records. Sending the entire catalog directory to the
planner caused gateway 403 responses in live tests, so it was removed from that
step. Retrieval still searches all 377 products.
Prompts distinguish questionnaires from reports, knowledge tests from simulations,
and hiring from development. They ask decision-changing clarifications, respect
"no preference," and preserve requirements during edits. Scope and prompt-injection
policies are explicit; their real-model effectiveness still needs live probes.

The selector returns IDs, not URLs. Python rejects IDs outside the evidence,
deduplicates selections, constructs canonical names/URLs, and derives all test codes
from catalog categories. Explicit exclusions filter candidates before selection.
Model-written links are stripped from prose. These checks protect structured
identities but do not guarantee factual correctness of every prose claim.

LiteLLM JSON mode and bounded reply length reduce malformed/truncated model output.
Live traces showed reasoning tokens consumed the completion budget. Explicitly
disabled extended thinking and larger bounded token budgets address that without
removing deadlines. Numeric model-generated IDs are normalized to catalog strings.
Overlong query lists are bounded to eight. Overlong selections are capped at ten
after validating all IDs, and their reply is rebuilt to match the returned items.
Pydantic validates requests, internal decisions, and the exact public response.
Invalid model output and provider failures produce a schema-valid response without
an unverified shortlist. The 26-second overall deadline, bounded individual calls,
and disabled SDK retries leave room under the 30-second limit. Docker expands the
injected PORT and binds to 0.0.0.0.

## Evaluation and limitations

Offline integration tests simulate gateway responses to check API validation,
catalog mapping, clarification/refusal branches, refinement/exclusions, comparison
evidence, confirmation, long histories, invalid IDs/JSON, canonical URLs, and
provider/semantic-search failure handling. These test application behavior, not
real model reasoning.

The raw-user-text BM25/fusion diagnostic averaged 0.704 candidate recall at 36
against final shortlists in C1-C10. This is not final recommendation Recall@5.
Lexical retrieval missed implied assessment needs, motivating query expansion and
semantic retrieval. No improvement is claimed without measured comparison.
The evaluation script supports live replay and reports final Recall@5, URL validity,
and latency. Fixed public user turns do not reproduce SHL's adaptive simulator.

After credentials became available, live chat and embedding connectivity passed,
and a genuine 377-record, 512-dimensional index was built and loaded successfully.
Five live probes passed for vague-query clarification, off-topic/legal refusal,
prompt injection, and a specific-skill recommendation. Those limited assertions
do not prove every explanation is grounded. The optional Streamlit UI is tested
with simulated HTTP responses; its history lives in the UI session, while the
backend remains stateless. Real public-trace replay reports are generated separately.

The final fixed replay completed all 10 cases and 38 chat calls with zero fallback
turns, valid catalog URLs throughout, and a maximum call time of 6.546 seconds.
Mean Recall@5 improved from 0.213 in the initial replay to 0.445 after the fixes.
Ranking still needs improvement; this is not a submission-score prediction.
All 22 offline tests and five live probes passed. Aggregate results are recorded
in evaluation/summary.json.

The supplied JSON credentials are imported into ignored local .env variables; both
secret files are excluded from Git and Docker. Production reads only the three
contract variables. Docker remains unavailable locally, so the official container
validator has not been passed. Missing model configuration is reported explicitly.

## AI assistance

OpenAI Codex assisted with assignment inspection, implementation, tests, and
documentation. Runtime uses the starter-enabled `claude-haiku-5.5` for conversation
and `text-embedding-3-small` for embeddings, through the supplied endpoint only.
