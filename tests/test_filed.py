"""Exits without a brand are filed: no question, no change of the stock."""
import pytest
from fastapi.testclient import TestClient
from test_away import PASSWORD, Fridge
from test_auto_add import stock

from fridge_vision.web import create_app

HERBS = {"product": "herbes", "brand": ""}


@pytest.fixture
def fridge(tmp_path):
    return Fridge(tmp_path)  # holds one "Skyr Nature" Danone


@pytest.mark.parametrize("minutes", [0, 120])
@pytest.mark.parametrize("confidence", [0.6, 0.95])
def test_filed_and_the_stock_does_not_move(fridge, minutes, confidence):
    page = TestClient(create_app(fridge.root, PASSWORD, fridge.stock))
    page.auth = ("x", PASSWORD)
    page.put("/api/settings", json={"away_minutes": minutes})
    fridge.stock.add("herbes", "", "Fruits et légumes", 1)  # same name: still too vague to remove it alone
    fridge.see(**HERBS, confidence=confidence)
    fridge.wait(200)
    state = fridge.state
    assert [f["product"] for f in state["filed"]] == ["herbes"] and not state["queue"] and not state["away"]
    assert stock(fridge)["herbes", ""] == 1


def test_taken_up_again(fridge):
    sid = fridge.see(**HERBS)
    fridge.stock.restore(sid, 0)
    fridge.wait(5)
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]
    fridge.stock.ignore(sid, 0)
    assert not fridge.state["queue"] and not fridge.state["filed"]
    fridge.stock.restore(sid, 0)
    assert len(fridge.state["queue"]) == 1
    fridge.stock.accept(sid, 0, "herbes", "", "Fruits et légumes", 1, "in")  # the way was read wrong
    assert stock(fridge)["herbes", ""] == 1 and not fridge.state["queue"]


@pytest.mark.parametrize("changes", [{"direction": "in"}, {"direction": "unknown"}, {"brand": "Yoplait"}])
def test_the_rest_is_still_asked(fridge, changes):
    fridge.see(**{**HERBS, **changes})
    fridge.wait(5)
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def test_it_can_still_be_the_return_of_a_product(fridge):
    fridge.see()
    fridge.see(brand="")
    fridge.wait(200)
    assert fridge.amount == 1 and not fridge.state["filed"] and not fridge.state["away"]


def test_undoing_put_back_resumes_the_delay(fridge):
    sid = fridge.see()
    fridge.stock.ignore(sid, 0)
    fridge.stock.restore(sid, 0)
    assert len(fridge.state["away"]) == 1 and not fridge.state["queue"]


def test_latest_first(fridge):
    fridge.see(**HERBS)
    fridge.see(**{**HERBS, "product": "pot"})
    assert [f["product"] for f in fridge.state["filed"]] == ["pot", "herbes"]
