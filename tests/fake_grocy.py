"""In-memory Grocy 4.7.1, modelled on its source: unique names, merged stock entries, stock log."""
import json

import httpx

KEY = "test-key-only"


class FakeGrocy:
    def __init__(self):
        self.tables = {"products": [], "product_groups": [], "userfields": [], "stock_log": [],
                       "locations": [{"id": 2, "name": "Fridge"}],
                       "quantity_units": [{"id": 3, "name": "Pack"}, {"id": 2, "name": "Piece"}]}
        self.brands, self.stock, self.calls = {}, {}, []
        self.fail = None  # (method, part of the path, "before" | "after" | "refuse" | "down"), used once
        self.transport = httpx.MockTransport(self.handle)

    def insert(self, table, row):
        row = {"id": max((r["id"] for r in self.tables[table]), default=0) + 1, **row}
        self.tables[table].append(row)
        return row

    def handle(self, request):
        path = request.url.path.removeprefix("/api/")
        self.calls.append((request.method, path))
        fault = None
        if self.fail and self.fail[0] == request.method and self.fail[1] in path:
            fault, self.fail = self.fail[2], None
        if fault == "down":
            raise httpx.ConnectError("no route", request=request)
        if fault == "before":
            raise httpx.ReadTimeout("slow", request=request)
        if request.headers.get("GROCY-API-KEY") != KEY:
            return httpx.Response(401, json={"error_message": "secret detail"})
        if fault == "refuse":
            return httpx.Response(400, json={"error_message": "secret detail"})
        status, answer = self.route(request, path.split("/"), json.loads(request.content or "{}"))
        if fault == "after":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(status, json=answer) if answer is not None else httpx.Response(status)

    def route(self, request, parts, body):
        method = request.method
        if method == "GET" and parts == ["stock"]:
            return 200, [{"product_id": p, "amount": n} for p, n in self.stock.items() if n > 0]
        if parts[0] == "objects" and method == "GET":
            return 200, self.select(parts[1], request.url.params)
        if parts[0] == "objects" and method == "POST":
            if any(r["name"] == body["name"] for r in self.tables[parts[1]]):
                return 400, {"error_message": "UNIQUE constraint failed"}
            return 200, {"created_object_id": self.insert(parts[1], body)["id"]}
        if parts[0] == "objects" and method == "PUT":
            next(r for r in self.tables[parts[1]] if r["id"] == int(parts[2])).update(body)
            return 204, None
        if parts[0] == "userfields" and method == "PUT":
            if not self.tables["userfields"]:
                return 400, {"error_message": "unknown field"}
            self.brands[int(parts[2])] = body["brand"]
            return 204, None
        if parts[:2] == ["stock", "products"]:
            product, amount = int(parts[2]), body["amount"]
            if parts[3] == "consume":
                amount = -amount
                if self.stock.get(product, 0) + amount < 0:
                    return 400, {"error_message": "Amount to be consumed cannot be > current stock amount"}
            self.stock[product] = self.stock.get(product, 0) + amount
            number = len(self.tables["stock_log"]) + 1
            halves = [amount] if abs(amount) < 2 or amount > 0 else [-1, amount + 1]  # consumption can span entries
            for part in halves:
                self.insert("stock_log", {"product_id": product, "amount": part, "undone": 0,
                                          "transaction_id": f"t{number}", "best_before_date": body.get("best_before_date")})
            return 200, []
        return 404, None

    def select(self, table, params):
        rows = [dict(r) for r in self.tables[table]]
        for query in params.get_list("query[]"):
            field, op, value = query.partition(">") if ">" in query else query.partition("=")
            rows = [r for r in rows if (r[field] > int(value) if op == ">" else str(r[field]) == value)]
        if params.get("order") == "id:desc":
            rows.sort(key=lambda r: -r["id"])
        if table == "products" and self.tables["userfields"]:
            for row in rows:
                row["userfields"] = {"brand": self.brands.get(row["id"])}
        return rows[:int(params.get("limit", 1000))]
