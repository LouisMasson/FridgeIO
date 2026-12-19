"""A product that leaves and does not come back is removed alone, but never in doubt."""
import pytest
from fake_grocy import KEY, FakeGrocy
from fastapi.testclient import TestClient
from test_stock import Clock, add_session

from fridge_vision.stock import Grocy, Stock
from fridge_vision.storage import write_json
from fridge_vision.web import create_app

PASSWORD = "test-password-only"
OUT = {"product": "skyr", "brand": "Danone", "variant": "", "quantity": 1, "direction": "out",
       "confidence": 0.9, "evidence_frame": 0, "group": "Produits laitiers"}


class Fridge:
    def __init__(self, root):
        self.root, self.clock, self.fake, self.count = root, Clock(), FakeGrocy(), 0
        self.stock = Stock(root, Grocy("http://grocy.test", KEY, self.fake.transport), self.clock)
        self.stock.add("Skyr Nature", "Danone", "Produits laitiers", 1)
        self.wait(1)

    def wait(self, minutes, connected=True):
        """Time goes by, checked every 20 s like the real loop."""
        for _ in range(round(minutes * 3)):
            self.clock.now += 20
            write_json(self.root / "status.json", {"connected": connected, "updated_at": self.clock.now})
            self.stock.tick()

    def see(self, **changes):
        self.count += 1
        sid = f"20260102-12{self.count:02d}00-000"
        add_session(self.root, sid, self.clock.now, [{**OUT, **changes}])
        self.clock.now += 10
        return sid

    @property
    def state(self):
        return self.stock.inventory()

    @property
    def amount(self):
        return next(p["amount"] for p in self.state["products"] if p["name"] == "Skyr Nature")


@pytest.fixture
def fridge(tmp_path):
    return Fridge(tmp_path)


def test_removed_after_the_delay(fridge):
    fridge.see()
    [away] = fridge.state["away"]
    assert (away["name"], away["brand"], away["quantity"]) == ("Skyr Nature", "Danone", 1) and not fridge.state["queue"]
    fridge.wait(118)
    assert fridge.amount == 1 and fridge.state["away"]
    fridge.wait(4)
    assert fridge.amount == 0
    state = fridge.state
    assert state["away"] == state["queue"] == []
    assert (state["history"][0]["source"], state["history"][0]["delta"]) == ("auto", -1)
    fridge.wait(10)
    assert len(fridge.state["history"]) == 2  # only once


def test_undoing_a_removal_is_final(fridge):
    fridge.see()
    fridge.wait(122)
    fridge.stock.undo(fridge.state["history"][0]["id"])
    fridge.wait(200)
    assert fridge.amount == 1 and not fridge.state["away"] and not fridge.state["queue"]


@pytest.mark.parametrize("back", [
    {"direction": "in"}, {"direction": "unknown"},
    {"direction": "out"},                      # the only one is already out: the model got the way wrong
    {"direction": "in", "brand": ""},          # label not read this time
    {"direction": "in", "product": "Skyr", "variant": "nature"},
])
def test_coming_back_changes_nothing(fridge, back):
    fridge.see()
    fridge.wait(30)
    fridge.see(**back)
    assert not fridge.state["away"] and not fridge.state["queue"]
    fridge.wait(200)
    assert fridge.amount == 1 and len(fridge.state["history"]) == 1
    fridge.see()  # it can leave again
    assert fridge.state["away"]


def test_another_product_does_not_count_as_a_return(fridge):
    fridge.see()
    fridge.see(direction="in", product="beurre", brand="Président")
    assert len(fridge.state["away"]) == 1 and len(fridge.state["queue"]) == 1


@pytest.mark.parametrize("changes", [
    {"confidence": 0.8}, {"brand": "Yoplait"}, {"brand": ""}, {"product": "beurre"}, {"quantity": 3}, {"direction": "unknown"}])
def test_a_doubt_waits_for_someone(fridge, changes):
    fridge.see(**changes)
    fridge.wait(200)
    assert fridge.amount == 1 and len(fridge.state["queue"]) == 1 and not fridge.state["away"]


def test_two_possible_products_wait_for_someone(fridge):
    fridge.stock.add("Skyr Vanille", "Danone", "Produits laitiers", 1)
    fridge.see()
    assert not fridge.state["away"] and fridge.state["queue"]
    fridge.see(variant="vanille")
    assert [a["name"] for a in fridge.state["away"]] == ["Skyr Vanille"]


def test_a_blind_camera_cannot_prove_that_nothing_came_back(fridge):
    fridge.see()
    fridge.wait(10)
    fridge.wait(3, connected=False)
    fridge.wait(120)
    assert fridge.amount == 1 and fridge.state["queue"] and not fridge.state["away"]


def test_a_short_cut_of_the_stream_is_fine(fridge):
    fridge.see()
    fridge.wait(10)
    fridge.wait(0.67, connected=False)
    fridge.wait(120)
    assert fridge.amount == 0


def test_a_pause_waits_for_someone(fridge):
    fridge.see()
    write_json(fridge.root / "capture.json", {"paused": True})
    fridge.wait(1)
    write_json(fridge.root / "capture.json", {"paused": False})
    fridge.wait(130)
    assert fridge.amount == 1 and fridge.state["queue"]


def test_a_stop_of_the_service_waits_for_someone(fridge):
    fridge.see()
    fridge.clock.now += 3 * 3600
    fridge.wait(1)
    assert fridge.amount == 1 and fridge.state["queue"]


def test_an_opening_never_analysed_waits_for_someone(fridge):
    fridge.see()
    sid = fridge.see()
    write_json(fridge.root / "sessions" / sid / "vision.json", {"error": "HTTP 503", "attempts": 5})
    fridge.wait(130)
    assert fridge.amount == 1 and fridge.state["queue"]


def test_delay_and_buttons(fridge):
    page = TestClient(create_app(fridge.root, PASSWORD, fridge.stock))
    page.auth = ("x", PASSWORD)
    sid = fridge.see()
    assert page.put("/api/settings", json={"away_minutes": 7}).status_code == 422
    assert page.put("/api/settings", json={"away_minutes": 0}).status_code == 200
    assert not fridge.state["away"] and fridge.state["queue"]  # never alone
    fridge.wait(300)
    assert fridge.amount == 1
    page.put("/api/settings", json={"away_minutes": 30})
    assert fridge.state["away"]
    assert page.post(f"/api/queue/{sid}/0/ignore").status_code == 200  # "Remis"
    fridge.wait(40)
    assert fridge.amount == 1 and not fridge.state["away"]
    sid = fridge.see()
    body = {"name": "Skyr Nature", "brand": "Danone", "group": "Produits laitiers", "quantity": 1, "direction": "out"}
    assert page.post(f"/api/queue/{sid}/0/accept", json=body).status_code == 200  # "Retirer"
    assert fridge.amount == 0


def test_grocy_down_keeps_everything_for_later(fridge):
    fridge.see()
    fridge.wait(119)
    fridge.fake.fail = ("POST", "consume", "after")  # applied, but the answer is lost
    fridge.wait(5)
    assert fridge.amount == 0 and [h["source"] for h in fridge.state["history"]] == ["auto", "manual"]
