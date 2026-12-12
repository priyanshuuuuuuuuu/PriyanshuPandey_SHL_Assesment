"""BM25 always works locally; a prebuilt embedded Chroma index adds semantics."""

import asyncio
import logging
from collections import defaultdict
from pathlib import Path

from rank_bm25 import BM25Okapi

from app.catalog import Catalog, ROOT, tokens, title_words

logger = logging.getLogger(__name__)
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 512
INDEX_PATH = ROOT / "index"
COLLECTION_NAME = "shl_catalog"

# Vocabulary aliases, not mappings from sample personas to expected answers.
ALIASES = {
    "opq": "occupational personality questionnaire opq32r",
    "gsa": "global skills assessment",
    "sjt": "situational judgment scenarios",
    "cognitive": "ability aptitude reasoning",
    "behaviour": "behavior personality",
    "reskilling": "skills development",
    "rest": "restful web services",
    "aws": "amazon web services",
}


def expand(query: str) -> str:
    additions = [value for key, value in ALIASES.items() if key in tokens(query)]
    return query + " " + " ".join(additions)


class Retriever:
    def __init__(self, catalog: Catalog, index_path: Path = INDEX_PATH):
        self.catalog = catalog
        self.ids = list(catalog.by_id)
        corpus = [tokens((catalog.by_id[pid]["name"] + " ") * 3 + catalog.documents[pid])
                  for pid in self.ids]
        self.bm25 = BM25Okapi(corpus)
        self.collection = None
        self.chroma = None
        if (index_path / "chroma.sqlite3").exists():
            try:
                import chromadb
                from chromadb.config import Settings

                self.chroma = chromadb.PersistentClient(
                    path=str(index_path), settings=Settings(anonymized_telemetry=False)
                )
                collection = self.chroma.get_collection(COLLECTION_NAME, embedding_function=None)
                metadata = collection.metadata or {}
                if (metadata.get("embedding_model") != EMBEDDING_MODEL
                        or metadata.get("embedding_dimensions") != EMBEDDING_DIMENSIONS
                        or collection.count() != len(self.ids)):
                    raise ValueError("Index metadata/count does not match the catalog configuration")
                stored = collection.get(include=["documents"])
                if dict(zip(stored["ids"], stored["documents"])) != catalog.documents:
                    raise ValueError("Index documents do not match the current catalog")
                self.collection = collection
            except Exception:
                logger.warning("Vector index unavailable; using BM25", exc_info=False)

    def lexical(self, query: str, limit: int = 24) -> list[str]:
        scores = self.bm25.get_scores(tokens(expand(query)))
        query_words = title_words(expand(query))
        scale = max(float(max(scores)), 1)
        asks_report = bool(query_words & {"report", "profile", "reporting"})
        for i, pid in enumerate(self.ids):
            name_words = title_words(self.catalog.by_id[pid]["name"])
            # Prefer a direct generic skill match over an unrequested vendor/version.
            if name_words and name_words <= query_words:
                scores[i] += scale * 2
            if self.catalog.kind(pid) == "report" and not asks_report:
                scores[i] *= 0.65
        ranked = sorted(range(len(scores)), key=lambda i: float(scores[i]), reverse=True)
        return [self.ids[i] for i in ranked[:limit] if scores[i] > 0]

    async def search(self, queries: list[str], client=None, pinned: list[str] | None = None,
                     limit: int = 36) -> list[str]:
        queries = [query for query in queries[:8] if query.strip()]
        rankings = [self.lexical(query) for query in queries]
        protected: list[str] = []
        for query, ranking in zip(queries, rankings):
            protected.extend(self.catalog.resolve(query)[:1])
            protected.extend(ranking[:2])
        if self.collection is not None and client is not None and queries:
            try:
                embedded = await client.embeddings.create(
                    model=EMBEDDING_MODEL, input=queries, dimensions=EMBEDDING_DIMENSIONS,
                    timeout=3.5,
                )
                vectors = [item.embedding for item in sorted(embedded.data, key=lambda x: x.index)]
                result = await asyncio.to_thread(
                    self.collection.query, query_embeddings=vectors, n_results=24, include=["distances"]
                )
                rankings.extend(result["ids"])
            except Exception:
                logger.warning("Semantic query failed; retaining BM25 results")

        # Reciprocal rank fusion combines ranks rather than incompatible raw scores.
        scores: dict[str, float] = defaultdict(float)
        for ranking in rankings:
            for rank, pid in enumerate(ranking, start=1):
                scores[pid] += 1 / (60 + rank)
        valid_pins = [pid for pid in (pinned or []) if pid in self.catalog.by_id]
        ranked = sorted(scores, key=scores.get, reverse=True)
        # Reserve coverage for each distinct need before global fusion fills the pool.
        pool = list(dict.fromkeys(valid_pins + protected + ranked))[:limit]
        dependencies = [parent for pid in pool for parent in self.catalog.dependencies(pid)]
        return list(dict.fromkeys(valid_pins + dependencies + pool))[:limit]
