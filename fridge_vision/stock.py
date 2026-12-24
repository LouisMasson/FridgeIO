"""Link with Grocy: what is in the fridge, what waits for a decision, and the movements made from here.

Grocy owns the products and the stock. data/stock.json only remembers the decisions and the movements
made from this page. Nothing reaches Grocy without someone pressing a button, with two exceptions: a product
seen leaving that did not come back in time is removed, see `_sort`; a new product of a known brand is added,
see `_new`.
"""
import logging
import os
import re
import threading
import time
from pathlib import Path

import httpx

from .brands import Brands
from .storage import GROUPS, OTHER_GROUP, SESSION_ID, is_paused, norm, read_json, write_json

log = logging.getLogger("fridge_vision.stock")

LOST_AFTER = 15  # seconds before an unanswered movement, absent from the Grocy log, is given up
NEVER = "2999-12-31"  # Grocy's own "does not expire"; without a date it would use today
HISTORY = 50
KEPT_MOVES = 1000
AWAY_CHOICES = (0, 30, 60, 120, 240)  # minutes before a product that left is removed; 0 = never alone
AWAY_DEFAULT = 120
AUTO_CONFIDENCE = 0.85  # below, a passage always waits for someone
ADD_AFTER = 60          # seconds before a new product is added alone: the next openings may show it better
SAME_PRODUCT = 600      # two readings this close, same kind but another brand: one of them is probably wrong
BLIND_SECONDS = 60      # a longer cut of the camera can hide a return
SILENT_SECONDS = 300    # so can a longer stop of this service
IGNORE_AFTER = 2        # a product already in stock, ignored by hand this many times, is filed alone


class StockError(Exception):
    """Shown to the user as is: never holds the key nor Grocy's own error text."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class Refused(StockError):
    """Grocy did not apply the request."""


class Lost(StockError):
    """No usable answer: the request may or may not have been applied."""


def grocy_name(name: str, brand: str) -> str:
    """Product names are unique in Grocy, so the brand is part of them."""
    return f"{name} ({brand})" if brand else name


class Grocy:
    def __init__(self, url: str, key: str, transport: httpx.BaseTransport | None = None):
        self.client = httpx.Client(base_url=url.rstrip("/") + "/api/", timeout=5, transport=transport,
                                   headers={"GROCY-API-KEY": key})
        self.has_brand_field = False

    def call(self, method: str, path: str, body: dict | None = None, params=None):
        try:
            response = self.client.request(method, path, json=body, params=params)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise Refused(503, "Grocy est injoignable.") from None
        except httpx.HTTPError:
            raise Lost(503, "Grocy ne répond pas.") from None
        if response.status_code >= 500:
            raise Lost(503, "Grocy est en erreur.")
        if response.status_code in (401, 403):
            raise Refused(502, "Grocy refuse la clé ou il lui manque des droits.")
        if not response.is_success:
            raise Refused(502, "Grocy a refusé l’opération.")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise Lost(503, "Réponse de Grocy illisible.") from None

    def rows(self, entity: str, *filters: str, **params) -> list[dict]:
        return self.call("GET", f"objects/{entity}", params=[("query[]", f) for f in filters] + list(params.items()))

    def products(self) -> list[dict]:
        groups = {int(g["id"]): g["name"] for g in self.rows("product_groups")}
        amounts = {int(s["product_id"]): float(s["amount"]) for s in self.call("GET", "stock")}
        found = []
        for row in self.rows("products"):
            if not int(row.get("active", 1)):
                continue
            brand = (row.get("userfields") or {}).get("brand") or ""
            amount = amounts.get(int(row["id"]), 0.0)
            found.append({
                "id": int(row["id"]), "full_name": row["name"], "brand": brand,
                "name": row["name"].removesuffix(f" ({brand})") if brand else row["name"],
                "group": groups.get(int(row.get("product_group_id") or 0), OTHER_GROUP),
                "amount": int(amount) if amount.is_integer() else round(amount, 2),
            })
        return found

    def group_id(self, name: str) -> int:
        for _ in range(2):
            for group in self.rows("product_groups"):
                if norm(group["name"]) == norm(name):
                    return int(group["id"])
            self.call("POST", "objects/product_groups", {"name": name})
        raise Lost(503, "Grocy n’a pas créé le groupe.")

    def default_id(self, entity: str, *names: str) -> int:
        rows = self.rows(entity)
        if not rows:
            raise Refused(502, "Grocy n’a ni emplacement ni unité : crée-les d’abord dans Grocy.")
        return int(next((r for r in rows if norm(r["name"]) in names), rows[0])["id"])

    def set_brand(self, product_id: int, brand: str) -> None:
        if not self.has_brand_field:
            if not any(f["name"] == "brand" for f in self.rows("userfields", "entity=products")):
                self.call("POST", "objects/userfields", {
                    "entity": "products", "name": "brand", "caption": "Marque",
                    "type": "text-single-line", "show_as_column_in_tables": 1})
            self.has_brand_field = True
        self.call("PUT", f"userfields/products/{product_id}", {"brand": brand})

    def create(self, name: str, brand: str, group: str) -> None:
        unit = self.default_id("quantity_units", "piece")
        self.call("POST", "objects/products", {
            "name": grocy_name(name, brand), "product_group_id": self.group_id(group),
            "location_id": self.default_id("locations", "fridge", "frigo", "refrigerateur"),
            "qu_id_purchase": unit, "qu_id_stock": unit, "default_best_before_days": -1})

    def last_log_id(self) -> int:
        rows = self.rows("stock_log", order="id:desc", limit=1)
        return int(rows[0]["id"]) if rows else 0

    def move(self, product_id: int, delta: int) -> None:
        if delta > 0:
            body = {"amount": delta, "best_before_date": NEVER, "transaction_type": "purchase"}
            self.call("POST", f"stock/products/{product_id}/add", body)
        else:
            self.call("POST", f"stock/products/{product_id}/consume", {"amount": -delta, "transaction_type": "consume"})

    def landed(self, product_id: int, after: int, delta: int) -> bool:
        """Did Grocy log this movement? One movement can span several rows of one transaction."""
        totals: dict[str, float] = {}
        for row in self.rows("stock_log", f"product_id={product_id}", f"id>{after}"):
            if not int(row.get("undone") or 0):
                totals[row["transaction_id"]] = totals.get(row["transaction_id"], 0) + float(row["amount"])
        return any(abs(total - delta) < 0.001 for total in totals.values())


def find(products: list[dict], name: str, brand: str) -> dict | None:
    for p in products:
        if (norm(p["name"]), norm(p["brand"])) == (norm(name), norm(brand)):
            return p
    full = norm(grocy_name(name, brand))  # also finds a product whose brand could not be saved
    return next((p for p in products if norm(p["full_name"]) == full), None)


def words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", norm(text)) if len(w) > 2}


def recognise(products: list[dict], item: dict, brand: str, coming_back: bool = False) -> dict | None:
    """The product of the stock seen in a passage, or None as soon as there is a doubt.

    The camera rarely words a product twice the same way: "skyr" then "Skyr Nature". With the same brand, one
    common word is enough if a single product has it. Without a brand, the names must be the same, except for
    a product coming back: a wrong guess then only keeps it in the stock.
    """
    full = f"{item['product']} {item['variant']}".strip()
    if exact := find(products, item["product"], brand) or find(products, full, brand):
        return exact
    if not brand and not coming_back:
        return None

    def compatible(other: str) -> bool:
        return norm(other) == norm(brand) or coming_back and not (other and brand)

    ranked = sorted(((len(words(p["name"]) & words(full)), p["id"], p) for p in products
                     if compatible(p["brand"]) and words(p["name"]) & words(item["product"])), reverse=True)
    if not ranked or len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return None
    return ranked[0][2]


class Stock:
    def __init__(self, data_dir: Path, grocy: Grocy | None, clock=time.time, brands: Brands | None = None):
        self.data_dir, self.grocy, self.clock = data_dir, grocy, clock
        self.brands = brands or Brands(data_dir, None, clock)
        self.path = data_dir / "stock.json"
        self.lock = threading.Lock()  # the page runs in one process: one change at a time
        if grocy and not self.path.is_file():
            # Openings recorded before the link was made are trials: they never enter the queue.
            self._save({"since": clock(), "next_id": 1, "moves": [], "decisions": {}, "items": {},
                        "pending": None, "ignored": {}})

    @classmethod
    def from_env(cls, data_dir: Path, env=os.environ) -> "Stock":
        url, key = env.get("GROCY_URL", "").strip(), env.get("GROCY_API_KEY", "").strip()
        return cls(data_dir, Grocy(url, key) if url and key else None, brands=Brands.from_env(data_dir, env))

    # --- reading ---

    def inventory(self) -> dict:
        result = {"configured": self.grocy is not None, "reachable": False, "updated_at": self.clock(),
                  "groups": list(GROUPS), "products": [], "queue": [], "away": [], "filed": [], "history": [],
                  "away_minutes": self.away_minutes(), "away_choices": AWAY_CHOICES, "auto_add": self.auto_add(),
                  "brands": {"model": self.brands.decider is not None, "error": self.brands.error, "proposals": []}}
        if not self.grocy:
            return result
        try:
            with self.lock:
                self._settle(self._load())
            products = self.grocy.products()
            result["reachable"] = True
        except StockError:
            products = []
        ledger = self._load()
        by_id = {p["id"]: p for p in products}
        result["groups"] += sorted({p["group"] for p in products} - set(GROUPS))
        result["products"] = [{k: p[k] for k in ("id", "name", "brand", "group", "amount")} for p in products]
        result["queue"], away, _, filed = self._sort(ledger, products)
        result["filed"] = filed[::-1][:HISTORY]
        result["away"] = [{k: v for k, v in entry.items() if k != "key"} for entry in away]
        result["brands"]["proposals"] = self._proposals(products)
        for move in ledger["moves"][:HISTORY]:
            known = by_id.get(move["product_id"], move)  # a product renamed since keeps one name everywhere
            result["history"].append({"name": known["name"], "brand": known["brand"],
                                      **{k: move[k] for k in ("id", "at", "delta", "source", "undone")}})
        return result

    def away_minutes(self) -> int:
        minutes = (read_json(self.data_dir / "settings.json") or {}).get("away_minutes")
        return minutes if minutes in AWAY_CHOICES else AWAY_DEFAULT

    def auto_add(self) -> bool:
        return (read_json(self.data_dir / "settings.json") or {}).get("auto_add") is not False

    def _proposals(self, products: list[dict]) -> list[dict]:
        found = []
        for p in products:
            right = self.brands.clean(p["name"], p["brand"])
            if p["amount"] > 0 and right and right != p["brand"]:
                found.append({"id": p["id"], "name": p["name"], "before": p["brand"], "after": right})
        return found

    def _sort(self, ledger: dict, products: list[dict]) -> tuple[list[dict], list[dict], list[str], list[dict]]:
        """Split the passages without a decision: those waiting for someone, the products that left and may
        come back, the keys of those that did come back, and the exits filed without a question.

        An exit without a brand says too little to touch the stock, and asking each time is a chore: it is
        only listed in the history, where someone can take it up again."""
        queue, away, back, filed = [], [], [], []
        minutes = self.away_minutes()
        for p in self._waiting(ledger, products):
            key, sure = f"{p['session_id']}/{p['item']}", p["confidence"] >= AUTO_CONFIDENCE
            vague = p["direction"] == "out" and not p["brand"] and key not in ledger.get("asked", [])
            if key in ledger.get("door", []) and key not in ledger.get("asked", []):
                filed.append(p)
                continue
            if not minutes or not sure or not products:
                (filed if vague else queue).append(p)
                continue
            # Seen again: it came back. Even if the model says "out": it cannot leave twice.
            seen = recognise([e["known"] for e in away if e["at"] < p["at"]], p, p["brand"], coming_back=True)
            entry = next((e for e in away if seen and e["product_id"] == seen["id"]), None)
            if entry and (p["direction"] != "out" or entry["quantity"] >= seen["amount"]):
                away.remove(entry)
                back += [entry["key"], key]
                continue
            if vague:
                filed.append(p)
                continue
            known = recognise([x for x in products if x["amount"] > 0], p, p["brand"])
            if p["direction"] in ("in", "unknown") and known and key not in ledger.get("asked", []) \
                    and ledger.get("ignored", {}).get(str(known["id"]), 0) >= IGNORE_AFTER:
                filed.append(p)  # a door product ignored twice: filed without asking, stock untouched
                continue
            if p["direction"] != "out" or not known or entry or p["quantity"] > known["amount"] \
                    or key in ledger.get("asked", []):
                queue.append(p)
                continue
            away.append({"key": key, "known": known, "product_id": known["id"], "name": known["name"],
                         "brand": known["brand"], "group": known["group"], "until": p["at"] + minutes * 60,
                         **{k: p[k] for k in ("session_id", "item", "at", "quantity", "image")}})
        return queue, [{k: v for k, v in e.items() if k != "known"} for e in away], back, filed

    def _waiting(self, ledger: dict, products: list[dict]) -> list[dict]:
        root, queue = self.data_dir / "sessions", []
        for path in sorted(root.iterdir()) if root.is_dir() else []:
            session = read_json(path / "session.json") if SESSION_ID.match(path.name) else None
            if not session or session["started_at"] <= ledger["since"]:
                continue
            files = [f["file"] for f in session.get("frames", [])]
            for index, item in enumerate(self._items(ledger, path.name)):
                if f"{path.name}/{index}" in ledger["decisions"]:
                    continue
                brand = self.brands.clean(item["product"], item["brand"]) or item["brand"]
                known = find(products, item["product"], brand)
                if item["direction"] == "out" and not known:
                    if known := recognise([p for p in products if p["amount"] > 0], item, brand):
                        item = {**item, "product": known["name"], "variant": ""}
                frame = min(item["evidence_frame"], len(files) - 1)
                queue.append({
                    **{k: item[k] for k in ("product", "variant", "quantity", "direction", "confidence")},
                    "brand": brand, "brand_read": item["brand"],
                    "session_id": path.name, "item": index, "at": session["started_at"],
                    "image": f"/sessions/{path.name}/{files[frame]}" if files else None,
                    "group": known["group"] if known else item.get("group", OTHER_GROUP),
                    "stock": known["amount"] if known else None,
                })
        return queue

    def _items(self, ledger: dict, session_id: str) -> list[dict]:
        """Items are frozen at the first decision: a new analysis must not bring them back."""
        if session_id in ledger["items"]:
            return ledger["items"][session_id]
        return (read_json(self.data_dir / "sessions" / session_id / "vision.json") or {}).get("items") or []

    # --- decisions on the queue ---

    def accept(self, session_id: str, item: int, name: str, brand: str, group: str, quantity: int,
               direction: str) -> int:
        with self.lock:
            ledger, key = self._open(session_id, item)
            decision = ledger["decisions"].get(key)
            if isinstance(decision, str):
                raise StockError(409, "Ce passage a été ignoré." if decision == "ignored" else "Ce produit est revenu.")
            if decision is not None:
                return decision  # pressed twice: counted once
            products = self.grocy.products()
            product = find(products, name, brand)
            if direction == "out" and not product:
                raise StockError(409, "Ce produit n’est pas dans le stock.")
            product = self._ensure(product, name, brand, group)
            self.brands.learn(self._items(ledger, session_id)[item]["brand"], brand)
            move = self._move(ledger, product, quantity if direction == "in" else -quantity, "camera", passage=key)
            self._reset_ignored(ledger, product["id"])  # a real entry stops the "door product" guess
            self._save(ledger)
            return move

    def ignore(self, session_id: str, item: int) -> None:
        with self.lock:
            ledger, key = self._open(session_id, item)
            if ledger["decisions"].get(key, "ignored") != "ignored":
                raise StockError(409, "Ce passage est déjà validé.")
            if key in ledger["decisions"]:
                return  # pressed twice: counted once
            self._decide(ledger, key, "ignored")
            if self._items(ledger, session_id)[item]["direction"] != "out" \
                    and (known := self._recognised(ledger, session_id, item, self._products())):
                ignored = ledger.setdefault("ignored", {})
                ignored[str(known["id"])] = ignored.get(str(known["id"]), 0) + 1
            self._save(ledger)

    def restore(self, session_id: str, item: int) -> None:
        with self.lock:
            ledger, key = self._open(session_id, item)
            decision = ledger["decisions"].get(key)
            if decision == "ignored":
                del ledger["decisions"][key]
            if decision is None or decision == "ignored" and self._items(ledger, session_id)[item]["direction"] == "in":
                self._ask(ledger, key)  # filed, or an entry that must not be added alone
            if known := self._recognised(ledger, session_id, item, self._products()):
                self._reset_ignored(ledger, known["id"])  # taken up again: the next passages are asked
            self._save(ledger)

    # --- by hand ---

    def add(self, name: str, brand: str, group: str, amount: int) -> int:
        with self.lock:
            ledger = self._ready()
            product = self._ensure(find(self.grocy.products(), name, brand), name, brand, group)
            return self._move(ledger, product, amount, "manual")

    def edit(self, product_id: int, name: str, brand: str, group: str) -> None:
        with self.lock:
            self._ready()
            products = self.grocy.products()
            product = self._product(products, product_id)
            if find([p for p in products if p["id"] != product_id], name, brand):
                raise StockError(409, "Un autre produit porte déjà ce nom et cette marque.")
            body = {"name": grocy_name(name, brand), "product_group_id": self.grocy.group_id(group)}
            self.grocy.call("PUT", f"objects/products/{product_id}", body)
            if brand != product["brand"]:
                self.grocy.set_brand(product_id, brand)
                self.brands.learn(product["brand"], brand)

    def set_brand(self, product_id: int, apply: bool) -> None:
        """Answer to a suggestion: use it, or keep the brand as it is."""
        product = self._product(self.grocy.products() if self.grocy else [], product_id)
        right = self.brands.clean(product["name"], product["brand"])
        if not apply:
            self.brands.keep(product["name"], product["brand"])
        elif right:
            self.edit(product_id, product["name"], right, product["group"])

    def move(self, product_id: int, delta: int) -> int:
        with self.lock:
            ledger = self._ready()
            return self._move(ledger, self._product(self.grocy.products(), product_id), delta, "manual")

    def undo(self, move_id: int) -> None:
        """Make the opposite movement. Grocy's own undo deletes the whole stock entry, and Grocy merges
        identical entries: it could remove more than this movement."""
        with self.lock:
            ledger = self._ready()
            move = next((m for m in ledger["moves"] if m["id"] == move_id), None)
            if not move:
                raise StockError(404, "Mouvement introuvable.")
            if not move["undone"]:
                product = self._product(self.grocy.products(), move["product_id"])
                self._move(ledger, product, -move["delta"], "manual", undoes=move_id)

    # --- alone, in the background ---

    def tick(self) -> None:
        """Settle the products that left, back in the fridge or gone for good, and add the new ones."""
        if not self.grocy:
            return
        blind = self._watch()
        with self.lock:
            ledger = self._ready()
            products = self.grocy.products()
            _, away, back, filed = self._sort(ledger, products)
            # Settled for good: once the product is finished, old passages must not come back as new ones.
            door = ledger.setdefault("door", [])
            if fresh := [k for p in filed if p["direction"] != "out"
                         and (k := f"{p['session_id']}/{p['item']}") not in door]:
                ledger["door"] = [*door, *fresh][-KEPT_MOVES:]
                self._save(ledger)
            for key in back:
                self._decide(ledger, key, "returned")
            if back:
                self._save(ledger)
            for entry in [e for e in away if e["until"] <= self.clock()]:
                if blind >= entry["at"] or self._unread_since(entry["at"]):
                    self._ask(ledger, entry["key"])
                    self._save(ledger)
                    continue
                product = self._product(self.grocy.products(), entry["product_id"])
                self._move(ledger, product, -entry["quantity"], "auto", passage=entry["key"])
                log.info("product %d removed, not seen back", entry["product_id"])
            products = self._add_new(ledger)
        queue = self._waiting(ledger, products)
        self.brands.ask([(p["product"], p["brand_read"], p["group"]) for p in queue]
                        + [(p["name"], p["brand"], p["group"]) for p in products if p["amount"] > 0])

    def _add_new(self, ledger: dict) -> list[dict]:
        products = self.grocy.products()
        if not self.auto_add():
            return products
        for p in self._sort(ledger, products)[0]:
            if not self._new(ledger, products, p):
                continue
            name = f"{p['product']} {p['variant']}".strip()
            # Bought again: it keeps the name it had in Grocy.
            product = recognise(products, p, p["brand"]) or find(products, name, p["brand"])
            product = self._ensure(product, name, p["brand"], p["group"])
            self._move(ledger, product, p["quantity"], "auto", passage=f"{p['session_id']}/{p['item']}")
            log.info("product %d added", product["id"])
            products = self.grocy.products()
        return products

    def _new(self, ledger: dict, products: list[dict], p: dict) -> bool:
        """Is this passage clearly a product that was not in the fridge? Any doubt waits for someone."""
        if p["direction"] != "in" or p["confidence"] < AUTO_CONFIDENCE or not self.brands.known(p["brand"]) \
                or f"{p['session_id']}/{p['item']}" in ledger.get("asked", []) or self.clock() - p["at"] < ADD_AFTER:
            return False
        kind, brand = words(p["product"]), norm(p["brand"])
        # Already there: bought again, or only put back. The camera cannot tell.
        if not kind or any(x["amount"] > 0 and norm(x["brand"]) in ("", brand) and kind & words(x["name"])
                           for x in products):
            return False
        for path in (self.data_dir / "sessions").iterdir():
            session = read_json(path / "session.json") if SESSION_ID.match(path.name) else None
            if not session or abs(session["started_at"] - p["at"]) > SAME_PRODUCT:
                continue
            if path.name not in ledger["items"] and "items" not in (read_json(path / "vision.json") or {}):
                return False  # not read yet, or never
            for item in self._items(ledger, path.name):
                other = norm(self.brands.clean(item["product"], item["brand"]) or item["brand"])
                if other and other != brand and kind & words(item["product"]):
                    return False
        return True

    def _watch(self) -> float:
        """Last time a return could have been missed: camera paused or cut, or this service stopped."""
        path, now = self.data_dir / "watch.json", self.clock()
        watch = read_json(path) or {"tick": 0, "blind": now, "down": None}
        status = read_json(self.data_dir / "status.json") or {}
        seeing = status.get("connected") and now - status.get("updated_at", 0) < BLIND_SECONDS
        watch["down"] = None if seeing else watch["down"] or now
        if is_paused(self.data_dir) or now - watch["tick"] > SILENT_SECONDS \
                or watch["down"] and now - watch["down"] >= BLIND_SECONDS:
            watch["blind"] = now
        write_json(path, {**watch, "tick": now})
        return watch["blind"]

    def _unread_since(self, at: float) -> bool:
        """Is there a later opening that the model could not read?"""
        root = self.data_dir / "sessions"
        for path in root.iterdir() if root.is_dir() else []:
            session = read_json(path / "session.json") if SESSION_ID.match(path.name) else None
            if session and session["started_at"] > at and "items" not in (read_json(path / "vision.json") or {}):
                return True
        return False

    # --- internals, called with the lock held ---

    def _load(self) -> dict:
        ledger = read_json(self.path)
        if not ledger:
            raise StockError(500, "Le fichier de suivi du stock est illisible.")
        return ledger

    def _save(self, ledger: dict) -> None:
        write_json(self.path, ledger)

    def _ready(self) -> dict:
        if not self.grocy:
            raise StockError(503, "Grocy n’est pas relié.")
        ledger = self._load()
        self._settle(ledger)
        return ledger

    def _open(self, session_id: str, item: int) -> tuple[dict, str]:
        ledger = self._ready()
        if not SESSION_ID.match(session_id) or not 0 <= item < len(self._items(ledger, session_id)):
            raise StockError(404, "Passage introuvable.")
        return ledger, f"{session_id}/{item}"

    def _ask(self, ledger: dict, key: str) -> None:
        """From now on this passage only moves the stock if someone says so."""
        ledger["asked"] = [*ledger.get("asked", []), key][-200:]

    def _products(self) -> list[dict]:
        """The current stock, empty when Grocy is unreachable."""
        try:
            return self.grocy.products()
        except StockError:
            return []

    def _recognised(self, ledger: dict, session_id: str, item: int, products: list[dict]) -> dict | None:
        """The in-stock product a passage is about, found by its Grocy id, or None in doubt."""
        raw = self._items(ledger, session_id)[item]
        brand = self.brands.clean(raw["product"], raw.get("brand")) or raw.get("brand")
        return recognise([x for x in products if x["amount"] > 0], raw, brand)

    def _reset_ignored(self, ledger: dict, product_id: int) -> None:
        """A real entry, a restore or an empty shelf: the "door product" count starts over."""
        ledger.setdefault("ignored", {}).pop(str(product_id), None)

    def _decide(self, ledger: dict, key: str, decision) -> None:
        session_id = key.split("/")[0]
        ledger["items"].setdefault(session_id, self._items(ledger, session_id))
        ledger["decisions"][key] = decision
        kept = {s for s in ledger["items"] if (self.data_dir / "sessions" / s).is_dir()} | {session_id}
        ledger["items"] = {s: v for s, v in ledger["items"].items() if s in kept}
        ledger["decisions"] = {k: v for k, v in ledger["decisions"].items() if k.split("/")[0] in kept}

    def _product(self, products: list[dict], product_id: int) -> dict:
        product = next((p for p in products if p["id"] == product_id), None)
        if not product:
            raise StockError(404, "Ce produit n’existe plus dans Grocy.")
        return product

    def _ensure(self, product: dict | None, name: str, brand: str, group: str) -> dict:
        if not product:
            try:
                self.grocy.create(name, brand, group)
            except Lost:
                pass  # created or not: the list below tells
            product = find(self.grocy.products(), name, brand)
            if not product:
                raise StockError(503, "Grocy n’a pas créé le produit. Réessaie.")
        if brand and not product["brand"]:
            self.grocy.set_brand(product["id"], brand)
            product = {**product, "name": name, "brand": brand}
        return product

    def _move(self, ledger: dict, product: dict, delta: int, source: str, passage=None, undoes=None) -> int:
        if product["amount"] + delta < 0:
            left = product["amount"]
            raise StockError(409, f"Il n’en reste que {left} en stock." if left else "Ce produit n’est plus en stock.")
        # Written before the call: if the answer is lost, _settle looks for it in the Grocy log.
        move = {"id": ledger["next_id"], "at": self.clock(), "product_id": product["id"], "name": product["name"],
                "brand": product["brand"], "delta": delta, "source": source, "passage": passage,
                "undoes": undoes, "after": self.grocy.last_log_id()}
        ledger["next_id"] += 1
        ledger["pending"] = move
        self._save(ledger)
        try:
            self.grocy.move(product["id"], delta)
        except Refused:
            ledger["pending"] = None
            self._save(ledger)
            raise
        except Lost:
            self._settle(ledger)
        else:
            self._commit(ledger)
        if 0 in (product["amount"], product["amount"] + delta):
            self._reset_ignored(ledger, product["id"])  # finished, or bought again after that
            self._save(ledger)
        return move["id"]

    def _settle(self, ledger: dict) -> None:
        """Find out what became of a movement whose answer was lost."""
        move = ledger["pending"]
        if not move:
            return
        if self.grocy.landed(move["product_id"], move["after"], move["delta"]):
            self._commit(ledger)
        elif self.clock() - move["at"] > LOST_AFTER:
            ledger["pending"] = None
            self._save(ledger)
        else:
            raise StockError(503, "Grocy tarde à répondre. Vérifie le stock dans quelques secondes.")

    def _commit(self, ledger: dict) -> None:
        move, ledger["pending"] = ledger["pending"], None
        if move["undoes"] is None:
            kept = ("id", "at", "product_id", "name", "brand", "delta", "source", "passage")
            ledger["moves"].insert(0, {**{k: move[k] for k in kept}, "undone": False})
            del ledger["moves"][KEPT_MOVES:]
            if move["passage"]:
                self._decide(ledger, move["passage"], move["id"])
        else:
            for original in ledger["moves"]:
                if original["id"] == move["undoes"]:
                    original["undone"] = True
                    if original["source"] == "auto":
                        self._decide(ledger, original["passage"], "ignored")  # it never left, or never came in
                    else:
                        ledger["decisions"].pop(original["passage"], None)  # back in the queue
                        if original["delta"] > 0:
                            self._ask(ledger, original["passage"])
        self._save(ledger)
