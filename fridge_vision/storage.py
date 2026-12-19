"""Files shared by the capture loop and the web page. Single source for paths and formats.

data/roi.json                      {"x","y","w","h"} as fractions of the image (0..1)
data/latest.jpg                    recent full frame, used to draw the zone
data/capture.json                  {"paused": bool}
data/stock.json                    decisions and movements made from the page, see stock.py
data/settings.json                 {"away_minutes": int, "auto_add": bool}
data/brands.json                   brands corrected by hand or by the model, see brands.py
data/watch.json                    when the camera last could not see, see stock.py
data/status.json                   {"connected": bool, "updated_at": epoch, "motion": float}
data/sessions/<id>/session.json    {"id","started_at","ended_at","peak_motion","frames":[{"file","ts","sharpness"}]}
data/sessions/<id>/label.json      {"readable": bool, "product": str, "brand": str, "direction": "in"|"out"} (all optional)
data/sessions/<id>/vision.json     {"model","at","attempts","raw","items":[...],"notes"} or {"error"}
"""
import json
import os
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

GROUPS = ("Produits laitiers", "Viandes et poissons", "Fruits et légumes", "Sauces et conserves", "Boissons", "Autres")
OTHER_GROUP = GROUPS[-1]
SESSION_ID = re.compile(r"^\d{8}-\d{6}-\d{3}$")  # UTC, YYYYMMDD-HHMMSS-mmm


@dataclass(frozen=True)
class Roi:
    x: float = 0.0
    y: float = 0.0
    w: float = 1.0
    h: float = 1.0

    def __post_init__(self):
        ok = 0 <= self.x < 1 and 0 <= self.y < 1 and self.w >= 0.02 and self.h >= 0.02
        if not ok or self.x + self.w > 1.001 or self.y + self.h > 1.001:
            raise ValueError("invalid zone")


def norm(text: str) -> str:
    """Comparison form: no case, no accents, no extra spaces."""
    text = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def write_bytes(path: Path, content: bytes) -> None:
    """Atomic write, so that a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(content)
    os.replace(tmp, path)


def write_json(path: Path, value) -> None:
    write_bytes(path, json.dumps(value).encode())


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def is_paused(data_dir: Path) -> bool:
    return (read_json(data_dir / "capture.json") or {}).get("paused") is True


def load_roi(data_dir: Path) -> Roi:
    try:
        return Roi(**read_json(data_dir / "roi.json", {}))
    except (TypeError, ValueError):
        return Roi()


def save_roi(data_dir: Path, roi: Roi) -> None:
    write_json(data_dir / "roi.json", asdict(roi))
