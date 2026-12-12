"""Build the permitted Chroma index from the unmodified catalog and SHL gateway."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from openai import OpenAI

from app.catalog import Catalog, ROOT
from app.retrieval import COLLECTION_NAME, EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, INDEX_PATH


def build_index(catalog: Catalog | None = None) -> int:
    import chromadb
    from chromadb.config import Settings

    catalog = catalog or Catalog()
    key = os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("OPENAI_BASE_URL")
    if not key or not base_url:
        raise ValueError("Set both OPENAI_API_KEY and OPENAI_BASE_URL before building the index")
    ids = list(catalog.by_id)
    documents = [catalog.documents[pid] for pid in ids]
    vectors: list[list[float]] = []
    # Finish remote embedding calls before modifying an existing index.
    with OpenAI(api_key=key, base_url=base_url, max_retries=0, timeout=20) as client:
        for start in range(0, len(documents), 64):
            result = client.embeddings.create(
                model=EMBEDDING_MODEL, input=documents[start:start + 64],
                dimensions=EMBEDDING_DIMENSIONS,
            )
            batch = sorted(result.data, key=lambda item: item.index)
            if len(batch) != len(documents[start:start + 64]):
                raise ValueError("Embedding response count mismatch")
            vectors.extend(item.embedding for item in batch)
    if any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
        raise ValueError("Embedding dimensions mismatch")
    store = chromadb.PersistentClient(
        path=str(INDEX_PATH), settings=Settings(anonymized_telemetry=False)
    )
    names = [collection.name for collection in store.list_collections()]
    if COLLECTION_NAME in names:
        store.delete_collection(COLLECTION_NAME)
    collection = store.create_collection(
        COLLECTION_NAME, embedding_function=None,
        metadata={"embedding_model": EMBEDDING_MODEL,
                  "embedding_dimensions": EMBEDDING_DIMENSIONS},
        configuration={"hnsw": {"space": "cosine"}},
    )
    collection.add(ids=ids, documents=documents, embeddings=vectors)
    return collection.count()


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    try:
        count = build_index()
    except Exception as error:
        # Avoid provider error bodies, which may contain request headers.
        print(f"Index build failed ({type(error).__name__}). Check credentials and gateway access.")
        raise SystemExit(1)
    print(f"Indexed {count} assessments with {EMBEDDING_MODEL}, {EMBEDDING_DIMENSIONS} dimensions.")
