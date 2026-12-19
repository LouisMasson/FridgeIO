import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fridge_vision.storage import Roi, load_roi, write_json
from fridge_vision.web import create_app

PASSWORD = "test-password-only"
ROOT = Path(__file__).parent.parent
SID = "20260101-120000-000"


@pytest.fixture
def client(tmp_path):
    folder = tmp_path / "sessions" / SID
    write_json(folder / "session.json", {
        "id": SID, "started_at": 1, "ended_at": 4, "peak_motion": 0.2,
        "frames": [{"file": "frame-00.jpg", "ts": 1, "sharpness": 10}],
    })
    (folder / "frame-00.jpg").write_bytes(b"jpeg")
    (tmp_path / "secret.txt").write_text("no")
    c = TestClient(create_app(tmp_path, PASSWORD))
    c.auth = ("test", PASSWORD)
    c.data_dir = tmp_path
    return c


def test_password_is_mandatory(tmp_path, client):
    with pytest.raises(RuntimeError):
        create_app(tmp_path, "")
    anonymous = TestClient(client.app)
    for url in ("/", "/essais", "/static/app.js", "/api/inventory", "/latest.jpg", "/api/state", f"/sessions/{SID}/frame-00.jpg"):
        assert anonymous.get(url).status_code == 401
        assert anonymous.get(url, auth=("test", "wrong")).status_code == 401


def test_label_is_counted(client):
    assert client.put(f"/api/sessions/{SID}/label", json={"readable": True}).status_code == 200
    state = client.get("/api/state").json()
    assert (state["total"], state["readable"], state["labelled"]) == (1, 1, 1)


def test_only_listed_images_are_served(client):
    assert client.get(f"/sessions/{SID}/frame-00.jpg").content == b"jpeg"
    for url in (f"/sessions/{SID}/session.json", f"/sessions/{SID}/..%2F..%2Fsecret.txt", "/sessions/..%2F/secret.txt"):
        assert client.get(url).status_code == 404


def test_zone_is_validated_and_saved(client):
    assert client.put("/api/roi", json={"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.5}).status_code == 200
    assert load_roi(client.data_dir) == Roi(0.1, 0.2, 0.5, 0.5)
    for bad in ({"x": 0.9, "y": 0, "w": 0.5, "h": 1}, {"z": 1}, {"x": 0, "y": 0, "w": 0, "h": 0}):
        assert client.put("/api/roi", json=bad).status_code == 422
    assert load_roi(client.data_dir) == Roi(0.1, 0.2, 0.5, 0.5)


def test_stale_status_means_disconnected(client):
    for age, expected in ((0, True), (60, False)):
        write_json(client.data_dir / "status.json", {"connected": True, "updated_at": time.time() - age, "motion": 0})
        assert client.get("/api/state").json()["connected"] is expected


def test_page_has_no_inline_code(client):
    for url in ("/", "/essais"):
        page = client.get(url)
        assert "'self'" in page.headers["content-security-policy"]
        assert "style=" not in page.text and "<script>" not in page.text
    assert "style=" not in client.get("/static/app.js").text
    assert json.loads(client.get("/api/state").text)["roi"]["w"] == 1.0


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_each_product_gets_its_drawing():
    expected = {
        "Skyr Nature": "yaourt", "Crème fraiche": "yaourt", "Yaourts à la myrtille": "yaourt", "Madame Loik": "yaourt",
        "lait demi-écrémé": "lait", "boisson végétale barista": "lait", "beurre": "beurre", "comté Montallier": "part",
        "Reblochon": "fromage", "fromage rapée": "rape", "Ketchup Zero": "ketchup", "jambon Le Supérieur": "jambon",
        "lardons Fumés": "lardons", "salade cœur de laitue": "salade", "Œufs": "oeufs", "Pommes de terre": "legumes",
    }
    code = (ROOT / "fridge_vision/static/icons.js").read_text() + (
        ";const missing = [...KINDS.map(([k]) => k), ...Object.values(BY_GROUP)].filter((k) => !ICONS[k]);"
        f"console.log(JSON.stringify([{json.dumps(list(expected))}.map((n) => kind(n, 'Produits laitiers')), missing]))")
    result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [list(expected.values()), []]
