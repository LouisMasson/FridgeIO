import json

import httpx
import pytest
from fastapi.testclient import TestClient

from fridge_vision import web
from fridge_vision.eval import compare, evaluate, rate, same
from fridge_vision.storage import read_json, write_json
from fridge_vision.vision import (
    MAX_ATTEMPTS, Budget, GeminiProvider, VisionError, analyse_session, parse, pending, provider_from_env,
)

ITEM = {"product": "Yaourts", "brand": "Danone", "variant": "nature", "quantity": 4,
        "direction": "in", "confidence": 0.9, "evidence_frame": 1}


def answer(*items):
    return json.dumps({"items": list(items), "notes": ""})


def session(tmp_path, sid="20260101-120000-000", started_at=1000):
    path = tmp_path / "sessions" / sid
    write_json(path / "session.json", {"id": sid, "started_at": started_at, "ended_at": started_at + 3,
                                       "peak_motion": 0.1, "frames": [{"file": "frame-00.jpg", "ts": 1, "sharpness": 1}]})
    (path / "frame-00.jpg").write_bytes(b"jpeg")
    return path


class Fake:
    name = "fake"

    def __init__(self, text):
        self.text = text

    def analyse(self, images):
        assert images == [b"jpeg"]
        if isinstance(self.text, Exception):
            raise self.text
        return self.text


def test_parse_bounds_values_and_rejects_other_shapes():
    item = parse(answer({**ITEM, "confidence": 7, "quantity": -2, "direction": "sideways"}))["items"][0]
    assert (item["confidence"], item["quantity"], item["direction"]) == (1.0, 1, "unknown")
    for bad in ("", "[]", "null", '{"items": 3}', '{"items": [1]}', '{"items": [{}]}'):
        with pytest.raises(VisionError):
            parse(bad)


def test_gemini_request_and_errors_never_expose_the_key():
    seen = {}

    def handler(request):
        seen["request"] = request
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": answer(ITEM)}]}}]})

    raw = GeminiProvider("k-secret", "m", httpx.MockTransport(handler)).analyse([b"jpeg"])
    assert parse(raw)["items"][0]["brand"] == "Danone"
    assert "k-secret" not in str(seen["request"].url)
    assert seen["request"].headers["x-goog-api-key"] == "k-secret"

    def broken(request):
        raise httpx.ConnectError("k-secret")

    for handler in (broken, lambda r: httpx.Response(403, text="k-secret"), lambda r: httpx.Response(200, json={})):
        with pytest.raises(VisionError) as error:
            GeminiProvider("k-secret", "m", httpx.MockTransport(handler)).analyse([b"jpeg"])
        assert "k-secret" not in str(error.value)


def test_no_key_means_no_provider():
    assert provider_from_env({}) is None
    assert provider_from_env({"GEMINI_API_KEY": " "}) is None


def test_only_recent_sessions_are_sent_and_retries_stop(tmp_path):
    path = session(tmp_path)
    assert pending(tmp_path, 1010) == [path]
    assert pending(tmp_path, 1000 + 7200) == []
    now = 1010
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert analyse_session(path, Fake(VisionError("HTTP 500")), now)["attempts"] == attempt
        now += 600
    assert pending(tmp_path, now) == []


def test_result_keeps_raw_answer(tmp_path):
    path = session(tmp_path)
    analyse_session(path, Fake(answer(ITEM)), 1010)
    result = read_json(path / "vision.json")
    assert result["raw"] == answer(ITEM) and result["items"][0]["direction"] == "in"
    assert pending(tmp_path, 1020) == []


def test_daily_budget_survives_a_restart(tmp_path):
    assert [Budget(tmp_path, 2).take(1000) for _ in range(3)] == [True, True, False]
    assert Budget(tmp_path, 2).take(1000 + 86400)


def test_eval_scores(tmp_path):
    assert same("yaourt", "Yaourts nature") and same("Crème fraîche", "creme fraiche épaisse")
    assert not same("lait", "chocolat") and not same("", "x")
    assert compare({"product": "lait", "brand": "", "direction": "in"}, {"items": []})["product_ok"] is False
    path = session(tmp_path)
    analyse_session(path, Fake(answer(ITEM)), 1010)
    write_json(path / "label.json", {"product": "yaourt", "brand": "Nestlé", "direction": "in"})
    rows = evaluate(tmp_path)
    assert [rate(rows, f) for f in ("product", "brand", "direction")] == [(1, 1), (0, 1), (1, 1)]


def test_page_is_locked_without_password(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("WEB_PASSWORD", raising=False)
    client = TestClient(web.app())
    for url in ("/", "/latest.jpg", "/api/state"):
        assert client.get(url).status_code == 503


def test_labels_are_merged(tmp_path):
    path = session(tmp_path)
    client = TestClient(web.create_app(tmp_path, "test-password-only"))
    client.auth = ("louis", "test-password-only")
    url = f"/api/sessions/{path.name}/label"
    assert client.put(url, json={"readable": True}).status_code == 200
    assert client.put(url, json={"product": "lait", "brand": "", "direction": None}).status_code == 200
    assert read_json(path / "label.json") == {"readable": True, "product": "lait", "brand": "", "direction": None}
    assert client.put(url, json={"direction": "up"}).status_code == 422


def test_overloaded_model_falls_back():
    import httpx

    from fridge_vision.vision import FALLBACK_MODELS, GeminiProvider

    def handler(request):
        if FALLBACK_MODELS[-1] not in request.url.path:
            return httpx.Response(503)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    provider = GeminiProvider("test-key", "gemini-main", transport=httpx.MockTransport(handler))
    assert provider.analyse([b"x"]) == "{}"
    assert provider.name == FALLBACK_MODELS[-1]


def test_verdicts_win_over_the_word_comparison(tmp_path):
    path = session(tmp_path)
    analyse_session(path, Fake(answer(ITEM)), 1010)
    client = TestClient(web.create_app(tmp_path, "test-password-only"))
    client.auth = ("louis", "test-password-only")
    url = f"/api/sessions/{path.name}/label"

    def scores():
        return {k: v[:2] for k, v in client.get("/api/state").json()["scores"].items()}

    client.put(url, json={"product": "dessert lacté"})
    assert scores()["product"] == [0, 1]
    client.put(url, json={"verdict_at": 1010, "product_ok": True})
    client.put(url, json={"verdict_at": 1010, "brand_ok": False})
    assert scores() == {"product": [1, 1], "brand": [0, 1], "direction": [0, 0]}
    # A new answer makes the old verdicts void, and they do not come back with the next one
    analyse_session(path, Fake(answer(ITEM)), 2020)
    assert scores() == {"product": [0, 1], "brand": [0, 0], "direction": [0, 0]}
    client.put(url, json={"verdict_at": 2020, "direction_ok": True})
    assert scores() == {"product": [0, 1], "brand": [0, 0], "direction": [1, 1]}


def test_useless_scan_is_not_scored_but_a_missed_product_is(tmp_path):
    path = session(tmp_path)
    analyse_session(path, Fake(answer()), 1010)
    client = TestClient(web.create_app(tmp_path, "test-password-only"))
    client.auth = ("louis", "test-password-only")
    url = f"/api/sessions/{path.name}/label"
    client.put(url, json={"verdict_at": 1010, "nothing_passed": True, "product_ok": None})
    state = client.get("/api/state").json()
    assert state["useless"] == 1 and state["scores"]["product"][:2] == [0, 0]
    client.put(url, json={"verdict_at": 1010, "nothing_passed": False, "product_ok": False})
    state = client.get("/api/state").json()
    assert state["useless"] == 0 and state["scores"]["product"][:2] == [0, 1]
