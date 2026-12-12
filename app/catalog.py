"""Read the supplied catalog without changing it; generate canonical API items."""

import json
import re
from pathlib import Path

from app.schemas import Recommendation

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "data" / "shl_product_catalog.json"
TYPE_CODES = {
    "Ability & Aptitude": "A",
    "Biodata & Situational Judgment": "B",
    "Competencies": "C",
    "Development & 360": "D",
    "Assessment Exercises": "E",
    "Knowledge & Skills": "K",
    "Personality & Behavior": "P",
    "Simulations": "S",
}


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:[+#]+)?", text.lower())


def document(item: dict) -> str:
    """One record per product. Save exactly this text in the vector index."""
    return "\n".join([
        f"Name: {item['name']}",
        f"Description: {item['description']}",
        f"Categories: {', '.join(item['keys'])}",
        f"Job levels: {', '.join(item['job_levels']) or 'Not specified'}",
        f"Languages: {', '.join(item['languages']) or 'Not specified'}",
        f"Duration: {item['duration'] or 'Not specified'}",
    ])


class Catalog:
    def __init__(self, path: Path = CATALOG_PATH):
        self.items = json.loads(path.read_text(encoding="utf-8"))
        self.by_id = {item["entity_id"]: item for item in self.items}
        self.by_url = {item["link"]: item for item in self.items}
        if len(self.by_id) != len(self.items) or len(self.by_url) != len(self.items):
            raise ValueError("Catalog IDs and URLs must be unique")
        self.documents = {item["entity_id"]: document(item) for item in self.items}
    def recommendation(self, product_id: str) -> Recommendation:
        item = self.by_id[product_id]
        codes = sorted({TYPE_CODES[key] for key in item["keys"]})
        return Recommendation(name=item["name"], url=item["link"], test_type=", ".join(codes))

    def evidence(self, product_id: str) -> dict:
        item = self.by_id[product_id]
        return {key: item[key] for key in (
            "entity_id", "name", "description", "keys", "job_levels", "languages", "duration"
        )}

    def mentioned(self, text: str) -> list[str]:
        """Resolve canonical names/URLs in earlier replies without fuzzy guessing."""
        lowered = text.lower()
        return [item["entity_id"] for item in self.items
                if item["link"].lower() in lowered or item["name"].lower() in lowered]
