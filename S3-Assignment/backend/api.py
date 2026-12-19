"""FastAPI local testing server (reuses S2's FastAPI + CORS + SSE streaming pattern).

Run from S3-Assignment root:
    uvicorn backend.api:app --reload --port 8000
"""
import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.agent.loop import DEFAULT_MEMORY, run_agent
from backend.config import get_settings
from backend.tools.tmdb_tools import close_tmdb_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_tmdb_client()


app = FastAPI(title="OTT Watchlist & Buzz Agent API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    chat_id: str = Field(default="api-default", min_length=1)


class ResetRequest(BaseModel):
    chat_id: str = Field(default="api-default", min_length=1)


@app.get("/health")
def health_check() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "main_model": s.gemini_main_model,
        "fast_model": s.gemini_fast_model,
        "search_primary": "tavily" if s.tavily_api_key else "duckduckgo_fallback",
        "active_chats": DEFAULT_MEMORY.active_count(),
        "ttl_hours": s.chat_memory_ttl_hours,
    }


@app.post("/reset")
def reset_chat(req: ResetRequest) -> dict[str, Any]:
    cleared = DEFAULT_MEMORY.reset(req.chat_id)
    return {"status": "ok", "chat_id": req.chat_id, "cleared": cleared}


@app.post("/chat")
async def chat(req: ChatRequest) -> dict[str, Any]:
    try:
        res = await run_agent(
            req.message,
            chat_id=req.chat_id,
            channel="api",
            memory=DEFAULT_MEMORY,
        )
        return {
            "answer": res.answer,
            "turns": res.turns,
            "elapsed_s": round(res.elapsed_s, 2),
            "thought_chunks": res.thought_chunks,
            "actions": res.actions,
            "log_path": res.log_path,
            "hit_max_steps": res.hit_max_steps,
            "error": res.error,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent error: {exc}") from exc


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def on_event(evt: dict[str, Any]) -> None:
        await queue.put(evt)

    async def worker() -> None:
        try:
            res = await run_agent(
                req.message,
                chat_id=req.chat_id,
                channel="api-stream",
                memory=DEFAULT_MEMORY,
                on_event=on_event,
            )
            await queue.put(
                {
                    "type": "result",
                    "answer": res.answer,
                    "turns": res.turns,
                    "elapsed_s": round(res.elapsed_s, 2),
                    "log_path": res.log_path,
                }
            )
        except Exception as exc:
            await queue.put({"type": "error", "message": str(exc)})
        finally:
            await queue.put(None)

    async def event_gen():
        task = asyncio.create_task(worker())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield _sse(item)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(event_gen(), media_type="text/event-stream")
