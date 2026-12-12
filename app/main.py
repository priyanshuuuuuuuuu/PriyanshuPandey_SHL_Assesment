"""FastAPI wiring. Startup performs no external calls and stores no user sessions."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from openai import AsyncOpenAI

from app.agent import Agent
from app.catalog import Catalog, ROOT
from app.retrieval import Retriever
from app.schemas import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)


async def prepare_index(app: FastAPI, catalog: Catalog):
    """Option B: build in the background, never block health on the gateway."""
    try:
        from scripts.build_index import build_index

        await asyncio.to_thread(build_index, catalog)
        app.state.agent.retriever = await asyncio.to_thread(Retriever, catalog)
        logger.info("Semantic catalog index ready")
    except Exception as error:
        logger.warning("Index build unavailable (%s); BM25 remains active", type(error).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_dotenv(ROOT / ".env")  # local convenience; injected env variables take precedence
    catalog = Catalog()
    retriever = Retriever(catalog)
    key = os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("OPENAI_BASE_URL")
    # Require BOTH: never accidentally send SHL credentials to a default provider.
    client = AsyncOpenAI(api_key=key, base_url=base_url, max_retries=0) if key and base_url else None
    app.state.agent = Agent(catalog, retriever, client)
    index_task = None
    if client is not None and retriever.collection is None:
        index_task = asyncio.create_task(prepare_index(app, catalog))
    yield
    if index_task is not None:
        index_task.cancel()
        try:
            await index_task
        except asyncio.CancelledError:
            pass
    if client is not None:
        await client.close()


app = FastAPI(title="SHL Assessment Recommender", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request):
    return await request.app.state.agent.chat(body.messages)
