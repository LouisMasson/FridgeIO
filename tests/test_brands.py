import json

import httpx
import pytest
from fake_grocy import KEY as GROCY_KEY, FakeGrocy
from test_stock import Clock, add_session

from fridge_vision.brands import NONE, OPTIONS, URL, Brands, Decider
from fridge_vision.stock import Grocy, Stock

KEY = "opencode-test-key"
DAIRY = "Produits laitiers"


class Model:
    """Answers like the decision endpoint."""

    def __init__(self):
        self.answers, self.status, self.seen = {}, 200, []

    def handle(self, request):
        assert str(request.url) == URL and request.headers["authorization"] == f"Bearer {KEY}"
        assert request.headers["user-agent"].startswith("fridgeio/")
        body = json.loads(request.content)
        self.seen.append(body["state"])
        assert len(body["questions"]["answer"]["criteria"]) <= 255
        choice, sure = self.answers.get(body["state"]["brand_read"] or body["state"]["product"], (NONE, 0.9))
        return httpx.Response(self.status, json={"answers": {"answer": {
            "type": "choice", "choice": choice, "probabilities": {choice: sure}, "confidence": sure}}})


@pytest.fixture
def model():
    return Model()


@pytest.fixture
def brands(tmp_path, model):
    return Brands(tmp_path, Decider(KEY, transport=httpx.MockTransport(model.handle)), Clock())


def test_simple_mistakes_need_no_model(brands, model):
    for read in ("presdent", "PRESIDENT", "président", "Presidént"):
        assert brands.clean("comté", read) == brands.clean("beurre", read) == "Président"
    assert brands.clean("lait", "alpro") == "Alpro"
    brands.ask([("beurre", "presdent", DAIRY)])
    assert model.seen == []


def test_the_model_is_asked_once(brands, model):
    model.answers = {"Dillanos": ("Délisse", 0.8), "Croizix": ("Coca-Cola", 0.4), "Madame Loik": ("Paysan Breton", 0.95)}
    products = [("skyr", "Dillanos", DAIRY), ("halloumi", "Croizix", DAIRY), ("Madame Loik", "", DAIRY), ("beurre", "", DAIRY)]
    assert brands.clean("skyr", "Dillanos") is None
    for _ in range(3):
        brands.ask(products)
    assert [brands.clean(n, b) for n, b, _ in products] == ["Délisse", "", "Paysan Breton", ""]
    assert len(model.seen) == 4
    assert set(model.seen[0]) == {"product", "brand_read", "group"}  # names only, never an image


def test_a_missing_brand_needs_more_certainty(brands, model):
    model.answers = {"beurre": ("Président", 0.8)}
    brands.ask([("beurre", "", DAIRY)])
    assert brands.clean("beurre", "") == ""


@pytest.mark.parametrize("status, text", [(401, "clé"), (403, "clé"), (429, "limite"), (500, "500")])
def test_a_refusal_is_explained_and_not_repeated(brands, model, caplog, status, text):
    model.status = status
    for _ in range(3):
        brands.ask([("skyr", "Dillanos", DAIRY)])
    assert len(model.seen) == 1 and text in brands.error and KEY not in caplog.text + brands.error
    model.status = 200
    brands.clock.now += 700
    brands.ask([("skyr", "Dillanos", DAIRY)])
    assert brands.error is None and len(model.seen) == 2


@pytest.mark.parametrize("answer", [{}, {"answers": {"answer": {"choice": "Marque inventée", "probabilities": {"Marque inventée": 1}}}}])
def test_a_strange_answer_is_refused(tmp_path, answer):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))
    brands = Brands(tmp_path, Decider(KEY, transport=transport), Clock())
    brands.ask([("skyr", "Dillanos", DAIRY)])
    assert brands.error and brands.clean("skyr", "Dillanos") is None


def test_learning_never_rewrites_a_real_brand(brands):
    brands.learn("Dillanos", "Délisse")
    brands.learn("Danone", "Délisse")  # this one was only misread
    brands.learn("Zorglub", "Zorglub")
    assert brands.clean("skyr", "dillanos") == "Délisse"
    assert brands.clean("skyr", "Danone") == "Danone"
    assert brands.clean("skyr", "Zorglub") is None


def test_stock_suggestions_and_queue(tmp_path, brands, model):
    model.answers = {"Dillanos": ("Délisse", 0.9)}
    clock, fake = brands.clock, FakeGrocy()
    stock = Stock(tmp_path, Grocy("http://grocy.test", GROCY_KEY, fake.transport), clock, brands)
    for name, brand in (("comté", "presdent"), ("beurre", "Président"), ("halloumi", "Presidant")):
        stock.add(name, brand, DAIRY, 1)
    item = {"product": "skyr", "brand": "Dillanos", "variant": "", "quantity": 4, "direction": "in",
            "confidence": 0.9, "evidence_frame": 0, "group": DAIRY}
    add_session(tmp_path, "20260102-120000-000", clock.now + 1, [item])
    stock.tick()
    state = stock.inventory()
    assert (state["queue"][0]["brand"], state["queue"][0]["brand_read"]) == ("Délisse", "Dillanos")
    first, second = state["brands"]["proposals"]
    assert (first["name"], first["before"], first["after"]) == ("comté", "presdent", "Président")
    assert fake.tables["products"][0]["name"] == "comté (presdent)"  # nothing changes before the answer
    stock.set_brand(first["id"], True)
    stock.set_brand(second["id"], False)
    state = stock.inventory()
    assert fake.tables["products"][0]["name"] == "comté (Président)" and fake.brands[1] == "Président"
    assert state["brands"]["proposals"] == []
    assert len(OPTIONS) < 255
