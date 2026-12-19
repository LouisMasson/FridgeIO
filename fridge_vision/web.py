"""Review page: draw the door zone, then say whether the brand is readable in each session."""
import os
import secrets
import time
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from .eval import GOALS, VERDICTS, evaluate, rate
from .storage import SESSION_ID, Roi, load_roi, read_json, save_roi, write_json

STATIC = Path(__file__).parent / "static"
STALE_AFTER = 15  # seconds without a status update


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


def create_app(data_dir: Path, password: str) -> FastAPI:
    if len(password) < 12:
        raise RuntimeError("WEB_PASSWORD is required (12 characters minimum)")
    basic = HTTPBasic()

    def login(credentials: HTTPBasicCredentials = Depends(basic)):
        if not secrets.compare_digest(credentials.password.encode(), password.encode()):
            raise HTTPException(401, "Mot de passe incorrect", {"WWW-Authenticate": "Basic"})

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(login)])

    @app.middleware("http")
    async def headers(request: Request, call_next):
        # Browsers cannot send JSON cross-site without a preflight, which is never granted here.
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

    @app.get("/static/{name}")
    def static(name: str):
        if name not in ("app.js", "style.css"):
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

    return app


def app() -> FastAPI:
    password = os.environ.get("WEB_PASSWORD", "")
    if len(password) < 12:
        # Fail closed, but say why: nothing is served until the password is set.
        locked = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @locked.get("/{path:path}")
        def explain(path: str):
            return PlainTextResponse("WEB_PASSWORD manquant dans Dokploy (12 caractères minimum).", 503)

        return locked
    return create_app(Path(os.environ.get("DATA_DIR", "data")), password)
