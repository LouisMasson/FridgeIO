"""A product already in stock that keeps being seen entering is filed after two ignores.

The product is recognised by its Grocy id, so a read that varies (\"ketchup\", \"Ketchup Heinz\")
still counts for the same product. The count survives a restart and a purge of the sessions,
and it starts over on an accept, a restore or an empty shelf.
"""
import shutil

import pytest
from fake_grocy import KEY, FakeGrocy
from fastapi.testclient import TestClient
from test_away import PASSWORD
from test_stock import Clock, add_session

from fridge_vision.stock import Grocy, Stock
from fridge_vision.storage import read_json, write_json
from fridge_vision.web import create_app

IN = {"product": "ketchup", "brand": "Heinz", "variant": "", "quantity": 1, "direction": "in",
      "confidence": 0.95, "evidence_frame": 0, "group": "Sauces et conserves"}


class Door:
    def __init__(self, root):
        self.root, self.clock, self.fake, self.count = root, Clock(), FakeGrocy(), 0
        self.stock = Stock(root, Grocy("http://grocy.test", KEY, self.fake.transport), self.clock)
        self.stock.add("Ketchup", "Heinz", "Sauces et conserves", 1)
        self.clock.now += 60  # past the "since" of the ledger, like the first wait in Fridge

    def see(self, **changes):
        self.count += 1
        sid = f"20260102-12{self.count:02d}00-000"
        add_session(self.root, sid, self.clock.now, [{**IN, **changes}])
        self.clock.now += 10
        return sid

    @property
    def state(self):
        return self.stock.inventory()

    @property
    def amount(self):
        return next(p["amount"] for p in self.state["products"] if p["name"] == "Ketchup")


@pytest.fixture
def fridge(tmp_path):
    return Door(tmp_path)


def test_two_ignores_then_filed(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    fridge.see()
    assert not fridge.state["queue"]
    assert [f["product"] for f in fridge.state["filed"]] == ["ketchup"]
    assert fridge.amount == 1  # the stock does not move


def test_one_ignore_is_still_asked(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.see()
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def test_a_different_name_of_the_same_product_is_filed(fridge):
    fridge.stock.ignore(fridge.see(), 0)                         # "ketchup"
    fridge.stock.ignore(fridge.see(product="Ketchup Heinz"), 0)  # read differently, same product
    fridge.see(product="ketchup")
    assert [f["product"] for f in fridge.state["filed"]] == ["ketchup"]
    assert fridge.amount == 1


def test_unknown_is_filed_too(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(direction="unknown"), 0)
    fridge.see(direction="unknown")
    assert not fridge.state["queue"] and fridge.state["filed"]


def test_another_product_of_the_same_brand_stays_asked(fridge):
    fridge.stock.add("Moutarde", "Heinz", "Sauces et conserves", 1)
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    fridge.see(product="moutarde")
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]
    assert fridge.amount == 1


def test_accept_resets_the_counter(fridge):
    fridge.stock.ignore(fridge.see(), 0)  # count = 1
    sid = fridge.see()
    fridge.stock.accept(sid, 0, "Ketchup", "Heinz", "Sauces et conserves", 1, "in")  # count = 0
    fridge.stock.ignore(fridge.see(), 0)  # count = 1, fresh
    fridge.see()  # asked again, not filed
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def test_restore_resets_the_counter(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    filed = fridge.see()
    assert fridge.state["filed"]
    fridge.stock.restore(filed, 0)
    assert not fridge.state["filed"]  # back in the queue
    fridge.see()  # asked again: the count was reset
    assert len(fridge.state["queue"]) == 2 and not fridge.state["filed"]


def test_an_empty_shelf_resets_the_counter(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.move(fridge.state["products"][0]["id"], -1)  # out of stock
    fridge.stock.add("Ketchup", "Heinz", "Sauces et conserves", 1)  # bought again
    fridge.see()
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def test_an_out_is_still_scheduled(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    fridge.see(direction="out")  # a real exit: scheduled as before, never filed
    assert len(fridge.state["away"]) == 1 and not fridge.state["filed"] and not fridge.state["queue"]
    assert fridge.amount == 1


def test_a_return_is_still_detected(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    fridge.see(direction="out")
    assert len(fridge.state["away"]) == 1
    fridge.see(direction="in")  # it comes back: handled before the rule
    assert not fridge.state["away"] and not fridge.state["filed"] and not fridge.state["queue"]
    assert fridge.amount == 1


def test_a_filed_entry_can_be_taken_up_again(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    filed = fridge.see()
    [entry] = fridge.state["filed"]
    assert entry["direction"] == "in" and entry["session_id"] == filed and entry["item"] == 0
    page = TestClient(create_app(fridge.root, PASSWORD, fridge.stock))
    page.auth = ("x", PASSWORD)
    assert page.post(f"/api/queue/{filed}/0/restore").status_code == 200
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def test_the_memory_survives_a_purge(fridge):
    fridge.stock.ignore(fridge.see(), 0)
    fridge.stock.ignore(fridge.see(), 0)
    assert read_json(fridge.root / "stock.json")["ignored"] == {"1": 2}
    shutil.rmtree(fridge.root / "sessions")
    fridge.see()  # still filed: the count is on disk, not in the purged decisions
    assert not fridge.state["queue"] and fridge.state["filed"]


def test_an_old_stock_file_without_the_field_is_readable(fridge):
    ledger = read_json(fridge.root / "stock.json")
    del ledger["ignored"]
    write_json(fridge.root / "stock.json", ledger)
    fridge.stock = Stock(fridge.root, fridge.stock.grocy, fridge.clock)
    assert fridge.stock.inventory()["reachable"]
    fridge.clock.now += 60  # past the new ledger's "since"
    fridge.see()  # no count yet: asked, not filed
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def test_pressing_ignore_twice_counts_once(fridge):
    sid = fridge.see()
    fridge.stock.ignore(sid, 0)
    fridge.stock.ignore(sid, 0)
    fridge.see()
    assert len(fridge.state["queue"]) == 1 and not fridge.state["filed"]


def filed_passages(fridge, count):
    for _ in range(2):
        fridge.stock.ignore(fridge.see(), 0)
    found = [fridge.see() for _ in range(count)]
    fridge.stock.tick()
    assert len(fridge.state["filed"]) == count
    return found


def test_taking_one_up_again_leaves_the_others_filed(fridge):
    first, *_ = filed_passages(fridge, 3)
    fridge.stock.restore(first, 0)
    assert [p["session_id"] for p in fridge.state["queue"]] == [first]
    assert len(fridge.state["filed"]) == 2


def test_a_finished_product_is_not_added_back_by_old_passages(fridge):
    filed_passages(fridge, 3)
    fridge.stock.move(fridge.state["products"][0]["id"], -1)
    fridge.clock.now += 3600
    fridge.stock.tick()
    assert fridge.amount == 0
    assert not fridge.state["queue"] and len(fridge.state["filed"]) == 3
