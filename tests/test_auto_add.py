"""A new product of a known brand is added alone, but never in doubt."""
import pytest
from fastapi.testclient import TestClient
from test_away import PASSWORD, Fridge

from fridge_vision.storage import write_json
from fridge_vision.web import create_app

IN = {"product": "lait", "brand": "Candia", "variant": "demi-écrémé", "quantity": 2, "direction": "in"}


@pytest.fixture
def fridge(tmp_path):
    return Fridge(tmp_path)  # holds one "Skyr Nature" Danone


def stock(fridge):
    return {(p["name"], p["brand"]): p["amount"] for p in fridge.state["products"] if p["amount"]}


def test_a_new_product_is_added_once(fridge):
    fridge.see(**IN)
    fridge.wait(0.67)
    assert len(fridge.state["queue"]) == 1  # the next openings may show it better
    fridge.wait(10)
    state = fridge.state
    assert stock(fridge)["lait demi-écrémé", "Candia"] == 2 and not state["queue"]
    assert (state["history"][0]["source"], state["history"][0]["delta"], len(state["history"])) == ("auto", 2, 2)
    fridge.stock.undo(state["history"][0]["id"])
    fridge.wait(10)
    assert ("lait demi-écrémé", "Candia") not in stock(fridge) and not fridge.state["queue"]


def test_bought_again_keeps_its_name(fridge):
    product = fridge.state["products"][0]
    fridge.stock.move(product["id"], -1)
    fridge.see(product="skyr", direction="in", quantity=4)
    fridge.wait(5)
    assert stock(fridge) == {("Skyr Nature", "Danone"): 4} and len(fridge.state["products"]) == 1


def test_a_misspelt_brand_is_corrected_first(fridge):
    fridge.see(**{**IN, "product": "beurre", "variant": "", "brand": "presdent"})
    fridge.wait(5)
    assert ("beurre", "Président") in stock(fridge)


@pytest.mark.parametrize("changes", [
    {"brand": ""}, {"brand": "Zorglub"}, {"confidence": 0.8}, {"direction": "unknown"}, {"direction": "out"},
    {"product": "skyr", "brand": "Danone", "variant": "vanille"},  # perhaps the one already there
])
def test_a_doubt_waits_for_someone(fridge, changes):
    fridge.see(**{**IN, **changes})
    fridge.wait(30)
    assert stock(fridge) == {("Skyr Nature", "Danone"): 1} and len(fridge.state["queue"]) == 1


def test_a_product_in_stock_without_brand_may_be_the_same(fridge):
    fridge.stock.add("lait", "", "Produits laitiers", 1)
    fridge.see(**IN)
    fridge.wait(5)
    assert len(fridge.state["queue"]) == 1


def test_two_brands_read_on_the_same_product(fridge):
    fridge.see(**IN)
    fridge.see(**{**IN, "brand": "Lactel"})
    fridge.wait(30)
    assert len(stock(fridge)) == 1 and len(fridge.state["queue"]) == 2
    fridge.see(**{**IN, "brand": "Oatly"})  # much later: another product
    fridge.wait(5)
    assert len(stock(fridge)) == 2


def test_an_opening_not_read_yet_holds_the_next_ones(fridge):
    sid = fridge.see()
    path = fridge.root / "sessions" / sid / "vision.json"
    write_json(path, {"error": "HTTP 503", "attempts": 1})
    fridge.see(**IN)
    fridge.wait(5)
    assert len(stock(fridge)) == 1
    write_json(path, {"items": []})
    fridge.wait(1)
    assert len(stock(fridge)) == 2


def test_what_someone_took_back_is_not_added_again(fridge):
    sid = fridge.see(**IN)
    fridge.stock.ignore(sid, 0)
    fridge.stock.restore(sid, 0)
    fridge.wait(10)
    assert len(stock(fridge)) == 1 and len(fridge.state["queue"]) == 1
    move = fridge.stock.accept(sid, 0, "lait", "Candia", "Produits laitiers", 2, "in")
    fridge.stock.undo(move)
    fridge.wait(10)
    assert len(stock(fridge)) == 1 and len(fridge.state["queue"]) == 1


def test_undoing_an_accepted_entry_does_not_add_it(fridge):
    sid = fridge.see(**IN)
    fridge.stock.undo(fridge.stock.accept(sid, 0, "lait", "Candia", "Produits laitiers", 2, "in"))
    fridge.wait(10)
    assert len(stock(fridge)) == 1 and len(fridge.state["queue"]) == 1


def test_setting(fridge):
    page = TestClient(create_app(fridge.root, PASSWORD, fridge.stock))
    page.auth = ("x", PASSWORD)
    assert fridge.state["auto_add"] is True
    page.put("/api/settings", json={"away_minutes": 60})
    page.put("/api/settings", json={"auto_add": False})
    assert (fridge.state["auto_add"], fridge.state["away_minutes"]) == (False, 60)
    fridge.see(**IN)
    fridge.wait(30)
    assert len(stock(fridge)) == 1 and len(fridge.state["queue"]) == 1


def test_lost_answer_is_not_counted_twice(fridge):
    fridge.see(**IN)
    fridge.fake.fail = ("POST", "/add", "after")
    fridge.wait(5)
    assert stock(fridge)["lait demi-écrémé", "Candia"] == 2
