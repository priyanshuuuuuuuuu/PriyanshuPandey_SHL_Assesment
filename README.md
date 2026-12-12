# Conversational SHL Assessment Recommender

A stateless FastAPI service grounded in the 377 supplied catalog products.
Read [CONTRACT.md](CONTRACT.md) for mandatory evaluator requirements,
[APPROACH.md](APPROACH.md) for design and validation limitations, and
[WALKTHROUGH.md](WALKTHROUGH.md) for an interview-oriented code explanation.

## Run locally (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Edit .env locally with the supplied OPENAI_API_KEY and OPENAI_BASE_URL.
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Interactive API explorer: http://localhost:8000/docs.
The local example uses 8000; the Docker entrypoint uses the injected PORT.
Never commit `.env`. Only the three starter environment variables are used.
Both model variables are required: there is no default-provider fallback.
Without credentials, health works and chat reports missing model configuration.

## Chat frontend

If SHL supplied `llm_api.json`, save it at the repository root. It is ignored by
Git and Docker. Import it locally; production still reads only the specified env vars:

```powershell
.venv\Scripts\python.exe scripts/import_credentials.py
.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
.\run_chat.ps1
```

If PowerShell blocks scripts, run `.venv\Scripts\python.exe scripts/run_chat.py` instead.
Open http://localhost:8501 to chat. The launcher uses port 8001 for FastAPI and 8501
for Streamlit, so it does not conflict with an older API on port 8000. Ctrl+C stops
both launched services. The UI maintains display history and sends the complete
conversation to the stateless backend. It supports new conversations and linked
recommendation cards. No Groq key is needed when SHL credentials are available.
The UI is optional and is excluded from the submission Docker image.

## API example

```powershell
Invoke-RestMethod http://localhost:8000/health
$body = @{ messages = @(@{ role = 'user'; content = 'Hiring a senior backend Java developer. Core Java, Spring and SQL are the priorities.' }) } | ConvertTo-Json -Depth 5
Invoke-RestMethod http://localhost:8000/chat -Method Post -ContentType 'application/json' -Body $body | ConvertTo-Json -Depth 8
```

For the next call, send the earlier user message, returned assistant `reply`, and
new user message in `messages`. There is no session ID or server-side history.
Responses have exactly `reply`, `recommendations`, and `end_of_conversation`.
Each recommendation contains `name`, `url`, and `test_type`. Clarifications,
refusals, and recoverable gateway failures use an empty recommendations array.

## Semantic index

```powershell
.venv\Scripts\python.exe scripts/build_index.py
```

Uses only the supplied gateway and `text-embedding-3-small`, at 512 dimensions.
Creates `index/`, storing exact documents and embedding metadata. A valid saved
index loads without network access. Without one, the service uses BM25 immediately
and attempts a background build when credentials are available. Failed embedding
calls never block health. Either commit the complete generated index directory
(including segment folders) or use the supported background startup build.
No semantic index is bundled before genuine credentials are available.

## Tests and evaluation

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts/check_local.py
.venv\Scripts\python.exe scripts/evaluate.py --mode retrieval
# Requires real credentials and consumes model credits:
.venv\Scripts\python.exe scripts/evaluate.py --mode agent --output evaluation/live-agent.json
.venv\Scripts\python.exe scripts/probe_behaviors.py
```

Offline tests simulate gateway output; they do not establish real model quality.
Retrieval mode measures candidate coverage from public user messages only.
Agent mode replays fixed public user turns against our actual replies, which is
different from SHL's adaptive simulated-user harness.
The latest measured integration and relevance results are in
[evaluation/summary.json](evaluation/summary.json). The fixed replay passed the
connectivity/schema checks; recommendation ranking still needs improvement.

## Required Docker validation

With Docker, bash, curl, and jq installed, run from the repository root:

```bash
./scripts/validate_submission.sh
```

The starter validator builds for linux/amd64, injects a non-default PORT and an
unreachable model endpoint, and checks startup/API behavior. It does not score
recommendation quality. The Python checker complements, not replaces, Docker checks.

```bash
docker build --platform linux/amd64 -t shl-recommender .
docker run --rm --env-file .env -e PORT=8937 -p 8937:8937 --cpus 2 --memory 4g shl-recommender
```

## Code map

| File | Responsibility |
|---|---|
| `app/main.py` | Startup, gateway configuration, health and chat routes |
| `app/schemas.py` | Public API and internal decision types |
| `app/catalog.py` | Catalog loading and canonical recommendations |
| `app/retrieval.py` | BM25, optional Chroma, rank fusion |
| `app/prompts.py` | Planner and grounded selector instructions |
| `app/agent.py` | Stateless workflow, timeouts, exclusions and validation |
| `scripts/build_index.py` | Reproducible permitted index build |
| `scripts/evaluate.py` | Public-trace diagnostics and live replay |
