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


def title_words(text: str) -> set[str]:
    return set(tokens(text)) - {"new", "shl", "the", "and", "level", "general"}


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
        self.aliases: dict[str, list[str]] = {}
        for item in self.items:
            names = [item["name"], re.sub(r"\s*\(New\)", "", item["name"], flags=re.I)]
            names.append(" ".join(word for word in tokens(item["name"])
                                  if word not in {"shl", "interactive", "new"}))
            for acronym in re.findall(r"\b[A-Z]{2,}\d*[a-z]?\b", item["name"]):
                if acronym not in {"NEW", "USA"}:
                    names.append(acronym)
                    if re.search(r"\d", acronym):
                        names.append(re.sub(r"\d.*", "", acronym))
            initials = "".join(word[0] for word in re.findall(r"[A-Za-z]+", item["name"])
                               if word.lower() not in {"the", "and", "new", "shl"})
            if 2 <= len(initials) <= 5:
                names.append(initials)
            for name in names:
                alias = " ".join(tokens(name))
                self.aliases.setdefault(alias, []).append(item["entity_id"])

    def kind(self, product_id: str) -> str:
        item = self.by_id[product_id]
        name, description = item["name"].lower(), item["description"].lower()
        if (re.search(r"\b(report|profile)\b", name)
                or description.startswith(("this report", "report for", "this opq ("))):
            return "report"
        return "assessment"

    def resolve(self, name: str, *, preferred: list[str] | None = None) -> list[str]:
        """Resolve catalog-derived aliases; questionnaires outrank reports for acronyms."""
        if name in self.by_id:
            return [name]
        exact = [pid for pid, item in self.by_id.items() if item["name"].casefold() == name.casefold()]
        if exact:
            return exact
        alias = " ".join(tokens(name))
        matches = list(dict.fromkeys(self.aliases.get(alias, [])))
        if not matches:
            target = title_words(name)
            matches = [pid for pid, item in self.by_id.items()
                       if target and target == title_words(item["name"])]
        prefer = set(preferred or [])
        return sorted(matches, key=lambda pid: (pid not in prefer, self.kind(pid) == "report",
                                                "interactive" not in tokens(self.by_id[pid]["name"]),
                                                len(tokens(self.by_id[pid]["name"]))))

    def dependencies(self, product_id: str) -> list[str]:
        """Find underlying assessments named by a reporting product's catalog text."""
        if self.kind(product_id) != "report":
            return []
        text = self.by_id[product_id]["name"] + " " + self.by_id[product_id]["description"]
        matches = set(self.mentioned(text))
        words = set(tokens(text))
        for alias, ids in self.aliases.items():
            if len(alias) >= 3 and " " not in alias and alias in words:
                matches.update(pid for pid in ids if self.kind(pid) == "assessment")
        return sorted(pid for pid in matches if self.kind(pid) == "assessment")

    def recommendation(self, product_id: str) -> Recommendation:
        item = self.by_id[product_id]
        codes = sorted({TYPE_CODES[key] for key in item["keys"]})
        return Recommendation(name=item["name"], url=item["link"], test_type=", ".join(codes))

    def evidence(self, product_id: str) -> dict:
        item = self.by_id[product_id]
        result = {key: item[key] for key in (
            "entity_id", "name", "description", "keys", "job_levels", "languages", "duration"
        )}
        result["product_kind"] = self.kind(product_id)
        result["underlying_assessment_ids"] = self.dependencies(product_id)
        return result

    def mentioned(self, text: str) -> list[str]:
        """Resolve canonical names/URLs in earlier replies without fuzzy guessing."""
        lowered = text.lower()
        return [item["entity_id"] for item in self.items
                if item["link"].lower() in lowered or item["name"].lower() in lowered]
