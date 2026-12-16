"""Compare the model with what Louis noted on the page. One product per session.

python -m fridge_vision.eval [--rerun]   (--rerun sends the noted sessions to the model again)
"""
import argparse
import csv
import os
import time
import unicodedata
from pathlib import Path

from .storage import SESSION_ID, read_json
from .vision import analyse_session, provider_from_env

GOALS = {"product": 80, "brand": 60, "direction": 85}


def words(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    tokens = "".join(c if c.isalnum() else " " for c in plain).split()
    return {t.rstrip("s") or t for t in tokens}


def same(expected: str, found: str) -> bool:
    """Every expected word is present: "yaourt" matches "Yaourts nature"."""
    return bool(words(expected)) and words(expected) <= words(found)


def compare(expected: dict, result: dict) -> dict:
    items = result.get("items") or []
    best = next((i for i in items if same(expected["product"], f"{i['product']} {i['variant']}")), None)
    item = best or (items[0] if items else {"product": "", "brand": "", "direction": ""})
    return {
        "found_product": item["product"], "found_brand": item["brand"], "found_direction": item["direction"],
        "product_ok": best is not None,
        "brand_ok": same(expected["brand"], item["brand"]) if expected.get("brand") else None,
        "direction_ok": item["direction"] == expected["direction"] if expected.get("direction") else None,
        "extra_items": max(0, len(items) - 1),
        "error": result.get("error", ""),
    }


def evaluate(data_dir: Path, provider=None) -> list[dict]:
    rows = []
    root = data_dir / "sessions"
    for path in sorted(root.iterdir()) if root.is_dir() else []:
        expected = read_json(path / "label.json") if SESSION_ID.match(path.name) else None
        if not expected or not expected.get("product"):
            continue
        result = analyse_session(path, provider, time.time()) if provider else read_json(path / "vision.json")
        if result:
            rows.append({"session": path.name, "product": expected["product"],
                         "brand": expected.get("brand") or "", "direction": expected.get("direction") or "",
                         **compare(expected, result)})
    return rows


def rate(rows: list[dict], field: str) -> tuple[int, int]:
    values = [r[f"{field}_ok"] for r in rows if r[f"{field}_ok"] is not None]
    return sum(values), len(values)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rerun", action="store_true")
    args = parser.parse_args()
    provider = provider_from_env() if args.rerun else None
    if args.rerun and provider is None:
        raise SystemExit("GEMINI_API_KEY manquante")
    data_dir = Path(os.environ.get("DATA_DIR", "data"))
    rows = evaluate(data_dir, provider)
    if not rows:
        raise SystemExit("Aucune session à la fois notée et analysée.")
    out = data_dir / "eval" / "results.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as file:
        writer = csv.DictWriter(file, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} session(s), détail dans {out}")
    for field, goal in GOALS.items():
        good, total = rate(rows, field)
        print(f"{field}: {good}/{total} ({100 * good / total:.0f} %, objectif {goal} %)" if total else f"{field}: rien à comparer")


if __name__ == "__main__":
    main()
