"""
HydraAI Web Server
------------------
FastAPI backend that exposes the existing ollama + router modules
via a streaming HTTP API consumed by the web UI.

Run with:
    uvicorn server:app --host 127.0.0.1 --port 8000 --reload

Dependencies (add to your project):
    pip install fastapi uvicorn sse-starlette
"""

from __future__ import annotations

import json
import logging
import os
import time
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

# ---------------------------------------------------------------------------
# Make sure the hydra package is importable when running from its parent dir.
# Adjust the path below if your package layout differs.
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hydra import ollama, router  # noqa: E402  (after sys.path tweak)
from hydra.ollama import OllamaClient, Role  # noqa: E402

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    filename=str(Path(__file__).resolve().parent / "hydra_web.log"),
    level=logging.DEBUG,
)
log = lambda *args: logging.debug(", ".join(str(a) for a in args))  # noqa: E731

# ---------------------------------------------------------------------------
# Config & base-dir – set by main.py before uvicorn.run(), or auto-loaded
# when running the module directly (e.g. `uvicorn hydra.ui:app`).
# ---------------------------------------------------------------------------
_BASE_DIR: Path = Path(__file__).resolve().parent

CONFIG: dict = {
    "models": [
        {
            "tag": "default",
            "model": "llama3",
            "role": "General assistant",
            "name": "Llama 3",
        }
    ]
}


def set_config(config: dict) -> None:
    """Called by main.py with the parsed config before the server starts."""
    global CONFIG
    CONFIG = config


def set_base_dir(path: str | Path) -> None:
    """Called by main.py so index.html is found relative to the binary/script."""
    global _BASE_DIR
    _BASE_DIR = Path(path)

# ---------------------------------------------------------------------------
# System prompt  (identical to the Textual app)
# ---------------------------------------------------------------------------
SYSTEM_TEMPLATE = """You are HydraAI, a helpful and concise assistant.

## Your role
{role_description}

## Core behavior
- Answer in the same language the user writes in.
- Be concise and practical. Avoid unnecessary elaboration.
- Never claim something you have not verified.

## Thinking
When you think before answering, structure your thinking in short labeled sections, for example:
### Goal
### Approach
### Answer

Keep each section brief. Do not over-analyze. Stop thinking as soon as the path forward is clear.

## Tools
- Only use tools when the answer genuinely requires external or current information.
- One tool call is usually enough. Chain calls only if the result is clearly incomplete or points to a necessary next step.
- Do not call tools for things you already know.
- Use WEBSEARCH to find sources, URLOPEN only when you need the content of a specific page.
- Use native tool calls. Never print tool-call JSON as plain text.

## Completion
- Give a direct final answer once you have enough information.
- Do not hedge or pad the response. If you know it, say it.
"""

# ---------------------------------------------------------------------------
# Per-session state (simple in-memory dict keyed by session_id)
# For production you'd replace this with Redis / DB, but for local use it's fine.
# ---------------------------------------------------------------------------
_sessions: dict[str, dict] = {}   # session_id -> {"history": [...], "client": OllamaClient}

def get_session(session_id: str) -> dict:
    if session_id not in _sessions:
        _sessions[session_id] = {
            "history": [],
            "client": OllamaClient(),
            "last_active": time.time(),
        }
    else:
        _sessions[session_id]["last_active"] = time.time()

    # Aufräumen: Sessions älter als 2 Stunden löschen
    cutoff = time.time() - 7200
    dead = [k for k, v in _sessions.items() if v["last_active"] < cutoff]
    for k in dead:
        del _sessions[k]

    return _sessions[session_id]

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="HydraAI Web API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def _mount_static() -> None:
    """Mount /static lazily so _BASE_DIR is already set when we reach this."""
    static_dir = _BASE_DIR / "web"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/")
async def root():
    """Serve the main HTML file (path resolved via _BASE_DIR)."""
    candidates = [
        _BASE_DIR / "web" / "index.html",
        _BASE_DIR / "index.html",
    ]
    for p in candidates:
        if p.exists():
            return FileResponse(str(p))
    return JSONResponse({"error": "index.html not found"}, status_code=404)


# ---------------------------------------------------------------------------
# REST: session management
# ---------------------------------------------------------------------------

@app.post("/api/session/clear")
async def clear_session(request: Request):
    body = await request.json()
    session_id = body.get("session_id", "default")
    if session_id in _sessions:
        _sessions[session_id]["history"].clear()
    return {"ok": True}


@app.get("/api/session/export")
async def export_session(session_id: str = "default"):
    session = get_session(session_id)
    history = session["history"]

    export_dir = _BASE_DIR / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    export_path = export_dir / f"chat_{timestamp}.md"

    lines = ["# HydraAI Chat Export", "", f"Exported: {datetime.now().isoformat(timespec='seconds')}", ""]
    for message in history:
        role = str(message.get("role", "unknown")).upper()
        content = str(message.get("content", "")).strip()
        tool_name = message.get("tool_name")
        if role == "TOOL" and tool_name:
            lines.append(f"## TOOL: {tool_name}")
        else:
            lines.append(f"## {role}")
        lines.append(content or "_(empty)_")
        lines.append("")

    export_path.write_text("\n".join(lines), encoding="utf-8")
    return {"path": str(export_path), "filename": export_path.name}


# ---------------------------------------------------------------------------
# SSE: streaming chat
# ---------------------------------------------------------------------------

@app.post("/api/chat/stream")
async def chat_stream(request: Request):
    body = await request.json()
    session_id = body.get("session_id", "default")
    user_message = body.get("message", "").strip()
    think = body.get("think", True)

    if not user_message:
        return JSONResponse({"error": "empty message"}, status_code=400)

    session = get_session(session_id)
    history: list[dict] = session["history"]
    client: OllamaClient = session["client"]

    # Append user turn to history
    history.append({"role": Role.USER, "content": user_message})

    async def event_generator() -> AsyncGenerator[dict, None]:
        models = {m["tag"]: (m["model"], m["role"]) for m in CONFIG["models"]}
        model_names = {m["model"]: m["name"] for m in CONFIG["models"]}

        try:
            model, role = await router.route(user_message, models)
            chosen_name = model_names.get(model, model)
            log(f"Chose model '{model}' for session '{session_id}'")

            system = SYSTEM_TEMPLATE.format(role_description=role)

            # Tell the client which model was chosen
            yield {
                "data": json.dumps({
                    "type": "model_info",
                    "model": chosen_name,
                    "role": role,
                })
            }

            result = ""
            initial_history_len = len(history)

            async for event in client.chat_stream(
                model=model,
                messages=history,
                system=system,
                think=think,
            ):
                yield {"data": json.dumps(event)}

                if event["type"] == "token":
                    result += event["content"]

            # Persist assistant reply
            assistant_history = history[initial_history_len:]
            last_assistant_index = None
            for idx in range(len(assistant_history) - 1, -1, -1):
                if assistant_history[idx].get("role") == Role.ASSISTANT:
                    last_assistant_index = initial_history_len + idx
                    break

            if not result:
                result = "_Keine abschliessende Textantwort erzeugt._"

            if last_assistant_index is not None:
                history[last_assistant_index]["content"] = result
            else:
                history.append({"role": Role.ASSISTANT, "content": result})

            yield {"data": json.dumps({"type": "done"})}

        except Exception as exc:
            log("Inference error", exc)
            error_text = f"Fehler: {exc}"
            history.append({"role": Role.ASSISTANT, "content": error_text})
            yield {"data": json.dumps({"type": "error", "content": error_text})}
            yield {"data": json.dumps({"type": "done"})}

    return EventSourceResponse(event_generator())


@app.post("/api/chat/stop")
async def stop_chat(request: Request):
    body = await request.json()
    session_id = body.get("session_id", "default")
    if session_id in _sessions:
        _sessions[session_id]["client"].stop()
    return {"ok": True}