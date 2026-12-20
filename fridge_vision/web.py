"""Pages: the fridge (/), and the trials page (/essais) to draw the zone and rate each opening."""
import logging
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import AfterValidator, BaseModel, Field

from .eval import GOALS, VERDICTS, evaluate, rate
from .storage import GROUPS, SESSION_ID, Roi, is_paused, load_roi, read_json, save_roi, write_json
from .stock import AWAY_CHOICES, Stock, StockError

STATIC = Path(__file__).parent / "static"
ASSETS = ("app.js", "icons.js", "style.css", "essais.js", "essais.css")
TICK_SECONDS = 20  # between two looks at the products that left
STALE_AFTER = 15  # seconds without a status update


def clean(text: str) -> str:
    """One line of plain text. Grocy filters HTML, so "<" and ">" would not come back unchanged."""
    return " ".join("".join(c if c.isprintable() and c not in "<>" else " " for c in text).split())


def clean_name(text: str) -> str:
    if not (text := clean(text)):
        raise ValueError("empty name")
    return text


Name = Annotated[str, Field(max_length=80), AfterValidator(clean_name)]
Brand = Annotated[str, Field(max_length=80), AfterValidator(clean)]
Quantity = Annotated[int, Field(ge=1, le=50)]


class Product(BaseModel):
    name: Name
    brand: Brand = ""
    group: Name = GROUPS[-1]


class NewProduct(Product):
    amount: Quantity


class Passage(Product):
    quantity: Quantity
    direction: Literal["in", "out"]


class Move(BaseModel):
    delta: int = Field(ge=-50, le=50)


class CaptureState(BaseModel):
    paused: bool


class Preferences(BaseModel):
    away_minutes: Literal[AWAY_CHOICES] | None = None
    auto_add: bool | None = None


class Suggestion(BaseModel):
    apply: bool


class Label(BaseModel):
    readable: bool | None = None
    product: str | None = Field(None, max_length=80)
    brand: str | None = Field(None, max_length=80)
    direction: Literal["in", "out"] | None = None
    # The reviewer's opinion of the answer dated verdict_at
    product_ok: bool | None = None
    brand_ok: bool | None = None
    direction_ok: bool | None = None
    nothing_passed: bool | None = None
    verdict_at: float | None = None


def same_site(request: Request) -> bool:
    """Browsers resend the password on their own: refuse changes asked by another site."""
    site = request.headers.get("sec-fetch-site")
    if site:
        return site in ("same-origin", "none")
    origin = request.headers.get("origin")
    return not origin or urlsplit(origin).netloc == request.headers.get("host")


def create_app(data_dir: Path, password: str, stock: Stock | None = None) -> FastAPI:
    if len(password) < 12:
        raise RuntimeError("WEB_PASSWORD is required (12 characters minimum)")
    basic = HTTPBasic()
    stock = stock or Stock(data_dir, None)

    def login(credentials: HTTPBasicCredentials = Depends(basic)):
        if not secrets.compare_digest(credentials.password.encode(), password.encode()):
            raise HTTPException(401, "Mot de passe incorrect", {"WWW-Authenticate": "Basic"})

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(login)])

    @app.middleware("http")
    async def headers(request: Request, call_next):
        if request.method not in ("GET", "HEAD") and not same_site(request):
            return JSONResponse({"detail": "Requête refusée."}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def session_dir(session_id: str) -> Path:
        path = data_dir / "sessions" / session_id
        if not SESSION_ID.match(session_id) or not (path / "session.json").is_file():
            raise HTTPException(404)
        return path

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/essais")
    def trials():
        return FileResponse(STATIC / "essais.html")

    @app.get("/static/{name}")
    def static(name: str):
        if name not in ASSETS:
            raise HTTPException(404)
        return FileResponse(STATIC / name)

    @app.get("/api/state")
    def state():
        status = read_json(data_dir / "status.json") or {}
        fresh = time.time() - status.get("updated_at", 0) < STALE_AFTER
        roi = load_roi(data_dir)
        sessions = []
        root = data_dir / "sessions"
        for path in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
            session = read_json(path / "session.json") if SESSION_ID.match(path.name) else None
            if session:
                label = read_json(path / "label.json") or {}
                vision = read_json(path / "vision.json") or {}
                sessions.append({
                    **session, "readable": label.get("readable"), "label": label,
                    "vision": {k: vision.get(k) for k in ("at", "items", "notes", "error")} if vision else None,
                })
        rows = evaluate(data_dir)
        return {
            "scores": {f: [*rate(rows, f), goal] for f, goal in GOALS.items()},
            "connected": bool(status.get("connected")) and fresh,
            "motion": status.get("motion", 0),
            "roi": {"x": roi.x, "y": roi.y, "w": roi.w, "h": roi.h},
            "sessions": sessions[:100],
            "total": len(sessions),
            "readable": sum(s["readable"] is True for s in sessions),
            "labelled": sum(s["readable"] is not None for s in sessions),
            "useless": sum(s["label"].get("nothing_passed") is True for s in sessions),
        }

    @app.get("/latest.jpg")
    def latest():
        path = data_dir / "latest.jpg"
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path)

    @app.get("/sessions/{session_id}/{name}")
    def image(session_id: str, name: str):
        path = session_dir(session_id)
        known = {f["file"] for f in (read_json(path / "session.json") or {}).get("frames", [])}
        if name not in known or Path(name).name != name or not (path / name).is_file():
            raise HTTPException(404)
        return FileResponse(path / name)

    @app.put("/api/roi")
    def set_roi(value: dict[str, float]):
        try:
            save_roi(data_dir, Roi(**value))
        except (TypeError, ValueError):
            raise HTTPException(422, "Zone invalide")
        return {"ok": True}

    @app.put("/api/sessions/{session_id}/label")
    def set_label(session_id: str, label: Label):
        path = session_dir(session_id) / "label.json"
        previous, changes = read_json(path) or {}, label.model_dump(exclude_unset=True)
        if "verdict_at" in changes and changes["verdict_at"] != previous.get("verdict_at"):
            previous = {k: v for k, v in previous.items() if k not in VERDICTS}  # they judged another answer
        write_json(path, {**previous, **changes})
        return {"ok": True}

    @app.exception_handler(StockError)
    def stock_error(request: Request, error: StockError):
        return JSONResponse({"detail": error.message}, error.status)

    @app.get("/api/inventory")
    def inventory():
        return {**stock.inventory(), "paused": is_paused(data_dir)}

    @app.post("/api/queue/{session_id}/{item}/accept")
    def accept(session_id: str, item: int, body: Passage):
        return {"booking_id": stock.accept(session_id, item, **body.model_dump())}

    @app.post("/api/queue/{session_id}/{item}/ignore")
    def ignore(session_id: str, item: int):
        stock.ignore(session_id, item)
        return {"ok": True}

    @app.post("/api/queue/{session_id}/{item}/restore")
    def restore(session_id: str, item: int):
        stock.restore(session_id, item)
        return {"ok": True}

    @app.post("/api/products")
    def add_product(body: NewProduct):
        return {"booking_id": stock.add(**body.model_dump())}

    @app.put("/api/products/{product_id}")
    def edit_product(product_id: int, body: Product):
        stock.edit(product_id, **body.model_dump())
        return {"ok": True}

    @app.post("/api/products/{product_id}/move")
    def move_product(product_id: int, body: Move):
        if not body.delta:
            raise HTTPException(422, "Quantité invalide")
        return {"booking_id": stock.move(product_id, body.delta)}

    @app.post("/api/history/{move_id}/undo")
    def undo(move_id: int):
        stock.undo(move_id)
        return {"ok": True}

    @app.put("/api/capture")
    def set_capture(body: CaptureState):
        write_json(data_dir / "capture.json", {"paused": body.paused})
        return {"ok": True}

    @app.put("/api/settings")
    def set_preferences(body: Preferences):
        path = data_dir / "settings.json"
        write_json(path, {**(read_json(path) or {}), **body.model_dump(exclude_none=True)})
        return {"ok": True}

    @app.post("/api/products/{product_id}/brand")
    def suggestion(product_id: int, body: Suggestion):
        stock.set_brand(product_id, body.apply)
        return {"ok": True}

    return app


def keep_stock(stock: Stock) -> None:
    """Background loop of the page: it must survive anything, and log no detail."""
    while True:
        try:
            stock.tick()
        except StockError as error:
            logging.getLogger("fridge_vision.stock").warning("%s", error.message)
        except Exception as error:
            logging.getLogger("fridge_vision.stock").error("background check failed: %s", type(error).__name__)
        time.sleep(TICK_SECONDS)


def app() -> FastAPI:
    password = os.environ.get("WEB_PASSWORD", "")
    if len(password) < 12:
        # Fail closed, but say why: nothing is served until the password is set.
        locked = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @locked.get("/{path:path}")
        def explain(path: str):
            return PlainTextResponse("WEB_PASSWORD manquant dans Dokploy (12 caractères minimum).", 503)

        return locked
    data_dir = Path(os.environ.get("DATA_DIR", "data"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stock = Stock.from_env(data_dir)
    threading.Thread(target=keep_stock, args=(stock,), daemon=True).start()
    return create_app(data_dir, password, stock)
