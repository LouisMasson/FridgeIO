import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fake_grocy import KEY, FakeGrocy
from fastapi.testclient import TestClient

from fridge_vision.stock import Grocy, Stock
from fridge_vision.storage import write_json
from fridge_vision.web import create_app

PASSWORD = "test-password-only"
OLD, SID = "20260101-120000-000", "20260102-120000-000"
MILK = {"product": "Lait", "brand": "Ferme du Val", "variant": "", "quantity": 2, "direction": "in",
        "confidence": 0.9, "evidence_frame": 7, "group": "Produits laitiers"}
ACCEPT = {"name": "Lait", "brand": "Ferme du Val", "group": "Produits laitiers", "quantity": 2, "direction": "in"}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def add_session(root, sid, started_at, items):
    folder = root / "sessions" / sid
    write_json(folder / "session.json", {"id": sid, "started_at": started_at, "ended_at": started_at + 4,
                                         "frames": [{"file": "frame-00.jpg"}, {"file": "frame-01.jpg"}]})
    write_json(folder / "vision.json", {"at": started_at + 5, "items": items})


@pytest.fixture
def page(tmp_path):
    fake, clock = FakeGrocy(), Clock()
    add_session(tmp_path, OLD, 900, [MILK])
    stock = Stock(tmp_path, Grocy("http://grocy.test:8101/", KEY, fake.transport), clock)
    add_session(tmp_path, SID, 1100, [MILK, {**MILK, "product": "Comté", "brand": "", "direction": "unknown"}])
    client = TestClient(create_app(tmp_path, PASSWORD, stock), raise_server_exceptions=False)
    client.auth = ("test", PASSWORD)
    client.fake, client.clock, client.data_dir, client.stock = fake, clock, tmp_path, stock
    return client


def inventory(page):
    return page.get("/api/inventory").json()


def amounts(page):
    return {(p["name"], p["brand"]): p["amount"] for p in inventory(page)["products"]}


def accept(page, item=0, **changes):
    return page.post(f"/api/queue/{SID}/{item}/accept", json={**ACCEPT, **changes})


def test_nothing_is_written_without_a_decision(page):
    state = inventory(page)
    assert state["configured"] and state["reachable"]
    assert [(q["session_id"], q["item"], q["product"], q["stock"]) for q in state["queue"]] == [
        (SID, 0, "Lait", None), (SID, 1, "Comté", None)]  # the trial recorded before the link is left out
    assert state["queue"][0]["image"] == f"/sessions/{SID}/frame-01.jpg"  # out of range frame
    assert {method for method, _ in page.fake.calls} == {"GET"}


def test_accept_creates_the_product_and_moves_the_stock(page):
    assert accept(page).status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 2}
    product = page.fake.tables["products"][0]
    assert product["name"] == "Lait (Ferme du Val)" and product["qu_id_stock"] == 2 and product["location_id"] == 2
    assert page.fake.tables["stock_log"][0]["best_before_date"] == "2999-12-31"
    state = inventory(page)
    assert [q["item"] for q in state["queue"]] == [1]
    assert state["products"][0]["group"] == "Produits laitiers"
    assert [(m["name"], m["delta"], m["source"], m["undone"]) for m in state["history"]] == [("Lait", 2, "camera", False)]


def test_two_brands_coexist_and_matching_ignores_case_and_accents(page):
    for name, brand in (("Comté", "Les Alpages"), ("comte ", "LES  ALPAGES"), ("Comté", ""), ("Comté", "Autre")):
        assert page.post("/api/products", json={"name": name, "brand": brand, "group": "Produits laitiers", "amount": 1}).status_code == 200
    assert amounts(page) == {("Comté", "Les Alpages"): 2, ("Comté", ""): 1, ("Comté", "Autre"): 1}


def test_double_press_counts_once(page):
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: accept(page), range(4)))
    assert {a.status_code for a in answers} == {200} and len({a.json()["booking_id"] for a in answers}) == 1
    assert amounts(page) == {("Lait", "Ferme du Val"): 2}


def test_lost_answer_after_the_movement_is_found_in_the_log(page):
    page.fake.fail = ("POST", "/add", "after")
    assert accept(page).status_code == 200
    assert accept(page).status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 2} and len(inventory(page)["history"]) == 1


def test_lost_consumption_spread_over_two_rows_is_found(page):
    accept(page)
    page.fake.fail = ("POST", "/consume", "after")
    assert page.post("/api/products/1/move", json={"delta": -2}).status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 0}


def test_lost_request_blocks_then_can_be_retried(page):
    page.fake.fail = ("POST", "/add", "before")
    assert accept(page).status_code == 503
    assert accept(page).status_code == 503  # too early to know: nothing is sent again
    assert not page.fake.tables["stock_log"]
    page.clock.now += 20
    assert accept(page).status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 2}


def test_late_movement_is_settled_after_a_restart(page):
    page.fake.fail = ("POST", "/add", "before")
    accept(page)
    page.fake.route(type("R", (), {"method": "POST"}), ["stock", "products", "1", "add"], {"amount": 2})  # arrives late
    page.stock = Stock(page.data_dir, page.stock.grocy, page.clock)
    assert [(m["delta"], m["source"]) for m in page.stock.inventory()["history"]] == [(2, "camera")]


def test_refusals_leave_no_trace(page):
    for fault in ("refuse", "down"):
        page.fake.fail = ("POST", "/add", fault)
        answer = accept(page)
        assert answer.status_code in (502, 503) and "secret" not in answer.text and KEY not in answer.text
    assert accept(page).status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 2}


def test_brand_that_could_not_be_saved_is_repaired(page):
    page.fake.fail = ("PUT", "userfields", "refuse")
    assert accept(page).status_code == 502
    assert accept(page).status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 2}


def test_stock_never_goes_below_zero(page):
    assert accept(page, direction="out").status_code == 409 and not page.fake.tables["products"]
    accept(page)
    answer = page.post("/api/products/1/move", json={"delta": -3})
    assert answer.status_code == 409 and answer.json()["detail"] == "Il n’en reste que 2 en stock."


def test_undo_returns_the_passage_to_the_queue(page):
    page.post("/api/products", json={"name": "Lait", "brand": "Ferme du Val", "amount": 3})
    booking = accept(page).json()["booking_id"]
    for _ in range(2):  # a second press changes nothing
        assert page.post(f"/api/history/{booking}/undo").status_code == 200
    assert amounts(page) == {("Lait", "Ferme du Val"): 3}
    state = inventory(page)
    assert [q["item"] for q in state["queue"]] == [0, 1]
    assert [m["undone"] for m in state["history"]] == [True, False]
    assert not any("undo" in path for _, path in page.fake.calls)
    assert accept(page).status_code == 200 and amounts(page) == {("Lait", "Ferme du Val"): 5}


def test_undo_is_refused_when_the_product_is_gone(page):
    booking = accept(page).json()["booking_id"]
    page.post("/api/products/1/move", json={"delta": -1})
    assert page.post(f"/api/history/{booking}/undo").status_code == 409


def test_ignore_restore_and_new_analysis(page):
    assert page.post(f"/api/queue/{SID}/0/ignore").status_code == 200
    assert accept(page).status_code == 409
    write_json(page.data_dir / "sessions" / SID / "vision.json", {"at": 1, "items": [MILK, MILK, MILK]})
    assert [(q["item"], q["product"]) for q in inventory(page)["queue"]] == [(1, "Comté")]
    page.post(f"/api/queue/{SID}/0/restore")
    assert [q["item"] for q in inventory(page)["queue"]] == [0, 1]
    accept(page)
    assert page.post(f"/api/queue/{SID}/0/ignore").status_code == 409
    for bad in (f"{SID}/9", "20990101-000000-000/0", "..%2F..%2Fx/0"):
        assert page.post(f"/api/queue/{bad}/ignore").status_code == 404


def test_edit_renames_and_refuses_a_duplicate(page):
    accept(page)
    page.post("/api/products", json={"name": "Beurre", "amount": 1})
    assert page.put("/api/products/1", json={"name": "Lait entier", "brand": "Autre", "group": "Boissons"}).status_code == 200
    assert inventory(page)["products"][0] == {"id": 1, "name": "Lait entier", "brand": "Autre", "group": "Boissons", "amount": 2}
    assert inventory(page)["history"][1]["name"] == "Lait entier"
    assert page.put("/api/products/1", json={"name": "beurre", "brand": "", "group": "Boissons"}).status_code == 409
    assert page.put("/api/products/1", json={"name": "Lait entier", "brand": "", "group": "Boissons"}).status_code == 200
    assert ("Lait entier", "") in amounts(page)
    assert page.put("/api/products/99", json={"name": "x", "brand": "", "group": "Autres"}).status_code == 404


def test_inputs_are_validated(page):
    for changes in ({"quantity": 0}, {"quantity": 51}, {"quantity": 1.5}, {"direction": "unknown"}, {"name": "  "},
                    {"name": "x" * 81}, {"name": "<>"}):
        assert accept(page, **changes).status_code == 422, changes
    for delta in (0, 51, -51):
        assert page.post("/api/products/1/move", json={"delta": delta}).status_code == 422
    assert not page.fake.tables["products"]


def test_unreachable_grocy_and_wrong_key(page):
    page.fake.fail = ("GET", "product_groups", "down")
    state = inventory(page)
    assert state["reachable"] is False and len(state["queue"]) == 2 and state["products"] == []
    page.stock.grocy.client.headers["GROCY-API-KEY"] = "wrong"
    assert inventory(page)["reachable"] is False and "secret" not in accept(page).text


def test_page_works_without_grocy(tmp_path):
    client = TestClient(create_app(tmp_path, PASSWORD))
    client.auth = ("test", PASSWORD)
    assert client.get("/api/inventory").json()["configured"] is False
    assert client.post("/api/products", json={"name": "Lait", "amount": 1}).status_code == 503
    assert not (tmp_path / "stock.json").exists()


def test_other_sites_cannot_change_anything(page):
    url = f"/api/queue/{SID}/0/ignore"
    for headers in ({"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}, {"origin": "http://evil.test"}):
        assert page.post(url, headers=headers).status_code == 403
    assert len(inventory(page)["queue"]) == 2
    assert page.post(url, headers={"origin": "http://testserver"}).status_code == 200
    assert TestClient(page.app).post(url).status_code == 401


def test_pause_is_kept_on_disk(page):
    assert inventory(page)["paused"] is False
    assert page.put("/api/capture", json={"paused": True}).status_code == 200
    assert inventory(page)["paused"] is True
    assert json.loads((page.data_dir / "capture.json").read_text()) == {"paused": True}


def test_key_is_never_stored(page):
    accept(page)
    assert KEY not in (page.data_dir / "stock.json").read_text() and KEY not in page.get("/api/inventory").text
