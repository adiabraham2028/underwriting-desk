import argparse
import asyncio
from contextlib import asynccontextmanager
import importlib
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
VERSION = "0.2.1"


def build_app(profile, assets, secret, port):
    if len(secret) < 48:
        raise ValueError("A private app session is required")
    profile.mkdir(mode=448, parents=True, exist_ok=True)
    path = profile / "underwriting.sqlite3"
    os.environ.update(
        DATABASE_URL="sqlite+aiosqlite:///" + path.as_posix(),
        JWT_SECRET=secrets.token_hex(48),
        LLM_PROVIDER="local",
        ANTHROPIC_API_KEY="",
        SEED_DEMO_DATA="false",
        DEV_QA_MODE="false",
    )
    installed_rules = os.environ.get("UNDERWRITING_INSTALLED_RULES")
    if installed_rules:
        from importlib.util import spec_from_file_location, module_from_spec

        spec = spec_from_file_location("services.seed_classifications", installed_rules)
        rules = module_from_spec(spec)
        spec.loader.exec_module(rules)
        sys.modules[spec.name] = rules
    from fastapi import FastAPI, Depends, Request
    from fastapi.responses import FileResponse, JSONResponse, Response
    from fastapi.staticfiles import StaticFiles
    from starlette.background import BackgroundTask
    from sqlalchemy import select, update
    from database import Base, engine, async_session_maker
    from routers.auth import create_access_token, get_current_user
    from schemas.user import UserOut
    from models import User, Template, Document
    from services.local_runtime import runtime
    from services.starter_workbook import starter_bytes

    @asynccontextmanager
    async def lifespan(app):
        from services.classification_schema import migrate_desktop_memory

        connection = sqlite3.connect(path)
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError("This profile requires a newer desktop app.")
            if (
                version < 2
                and connection.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
            ):
                handle, temporary = tempfile.mkstemp(prefix="before-upgrade-", dir=profile)
                os.close(handle)
                try:
                    saved = sqlite3.connect(temporary)
                    try:
                        connection.backup(saved)
                        saved.execute("PRAGMA journal_mode=DELETE")
                        if saved.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                            raise RuntimeError("The previous workspace could not be backed up.")
                    finally:
                        saved.close()
                    dest = profile / "underwriting-pre-v2.sqlite3"
                    if dest.exists():
                        dest = profile / (
                            "underwriting-pre-v2-" + secrets.token_hex(6) + ".sqlite3"
                        )
                    os.replace(temporary, dest)
                finally:
                    Path(temporary).unlink(missing_ok=True)
            connection.execute("PRAGMA journal_mode=WAL")
        finally:
            connection.close()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await migrate_desktop_memory(conn)
            await conn.exec_driver_sql("PRAGMA user_version=2")
        async with async_session_maker() as db:
            user = await db.scalar(select(User).limit(1))
            if not user:
                user = User(
                    email="analyst@desk.local",
                    full_name="Local Analyst",
                    role="admin",
                    password_hash="disabled",
                )
                db.add(user)
                await db.flush()
            if not await db.scalar(
                select(Template.id).where(
                    Template.is_default.is_(True), Template.is_active.is_(True)
                )
            ):
                db.add(
                    Template(
                        name="Underwriting starter",
                        version=1,
                        is_default=True,
                        file_data=starter_bytes(),
                        cell_mapping={},
                        created_by=user.id,
                    )
                )
            await db.execute(
                update(Document)
                .where(Document.extraction_status.in_(["pending", "processing"]))
                .values(
                    extraction_status="failed",
                    extraction_error="Processing was interrupted. Reprocess this document.",
                )
            )
            await db.commit()
            app.state.analyst = UserOut.model_validate(user)
        print(f"DESK_READY {port}", flush=True)
        try:
            yield
        finally:
            runtime.stop()
            await engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    host = f"127.0.0.1:{port}"

    @app.middleware("http")
    async def restrict_local(request: Request, call_next):
        origin = request.headers.get("origin")
        if (
            request.headers.get("host") != host
            or (origin and origin != "http://" + host)
            or (
                not secrets.compare_digest(
                    request.headers.get("x-desk-instance", "").encode(), secret.encode()
                )
            )
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.get("/api/desktop/session")
    async def session():
        user = app.state.analyst
        return {
            "access_token": create_access_token({"sub": str(user.id)}),
            "token_type": "bearer",
            "user": user,
            "version": VERSION,
            "data_dir": str(profile),
            "model_ready": runtime.installed,
        }

    @app.get("/api/desktop/backup")
    def backup(user=Depends(get_current_user)):
        fd, name = tempfile.mkstemp(suffix=".sqlite3", dir=profile)
        os.close(fd)
        try:
            src = sqlite3.connect(path)
            out = sqlite3.connect(name)
            try:
                src.backup(out)
                out.execute("PRAGMA journal_mode=DELETE")
                if out.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("Backup integrity check failed")
            finally:
                out.close()
                src.close()
            return FileResponse(
                name,
                filename="DESK-backup.sqlite3",
                media_type="application/octet-stream",
                background=BackgroundTask(Path(name).unlink, missing_ok=True),
            )
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

    for module in (
        "deals",
        "documents",
        "templates",
        "desktop_models",
        "ai",
        "classification",
        "knowledge_base",
        "workbook_memory",
        "expense_comps",
        "rent_roll_desc1",
        "client_templates",
    ):
        app.include_router(importlib.import_module("routers." + module).router, prefix="/api")

    @app.get("/api/auth/me")
    async def me(user=Depends(get_current_user)):
        return UserOut.model_validate(user)

    if (assets / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=assets / "assets"), name="assets")

    @app.get("/{route:path}")
    async def spa(route: str):
        if route.startswith("api/") or not (assets / "index.html").is_file():
            return JSONResponse({"detail": "Not found"}, status_code=404)
        return FileResponse(assets / "index.html")

    return app


def main():

    def offline(event, args):
        if (
            event == "socket.connect"
            and isinstance(args[1], tuple)
            and (args[1][0] not in ("127.0.0.1", "::1"))
        ):
            raise PermissionError("This application only connects to localhost.")
        if event == "socket.getaddrinfo" and args[0] not in ("127.0.0.1", "::1", "localhost", None):
            raise PermissionError("External name resolution is disabled.")

    sys.addaudithook(offline)
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--assets", type=Path, default=BASE.parent / "frontend" / "dist")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    os.umask(63)
    secret = sys.stdin.readline().strip()
    if len(secret) < 48:
        raise SystemExit("Launch from the DESK desktop application.")
    sock = socket.socket()
    sock.bind(("127.0.0.1", args.port))
    app = build_app(args.profile.resolve(), args.assets.resolve(), secret, sock.getsockname()[1])
    config = uvicorn.Config(
        app,
        access_log=False,
        log_level="warning",
        proxy_headers=False,
        timeout_graceful_shutdown=8,
        ws="none",
        loop="asyncio",
        http="h11",
    )
    server = uvicorn.Server(config)

    def watch_parent():
        sys.stdin.readline()
        server.should_exit = True

    threading.Thread(target=watch_parent, daemon=True).start()
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
