import json
import os
from typing import Literal, Optional
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

load_dotenv()

app = FastAPI(title="Page-to-Action & Summary Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ActionItem(BaseModel):
    task: str = Field(description="Clear, actionable next step.")
    priority: Literal["high", "medium", "low"] = Field(
        description="Urgency or importance of the task."
    )
    due_date: Optional[str] = Field(
        default=None,
        description="Mentioned deadline or date if any, otherwise null.",
    )


class PageAnalysisResponse(BaseModel):
    title: str = Field(description="Concise title describing the content.")
    content_type: Literal[
        "article", "email", "documentation", "issue", "meeting_notes", "other"
    ] = Field(description="Detected category of the content.")
    tldr: str = Field(description="1-2 sentence high-level summary.")
    key_points: list[str] = Field(
        description="Important points scaled to the length and density of the content."
    )
    action_items: list[ActionItem] = Field(
        description="Concrete action items extracted from the content. Empty list if none."
    )


class AnalyzeRequest(BaseModel):
    content: str = Field(..., min_length=1)
    url: Optional[str] = None
    page_title: Optional[str] = None
    source_mode: Literal["selection", "section", "page"] = "page"


SYSTEM_INSTRUCTION = (
    "You are an expert productivity assistant. Analyze the provided web content "
    "and return a structured summary and actionable checklist. "
    "Scale the number of key_points naturally to the length and information density "
    "of the content (e.g., 2-3 for short text, 5-8+ for long/dense content). "
    "Extract concrete action_items only if they are implied or stated; if it is purely "
    "informational, return an empty list or suggest 1-2 relevant follow-ups if helpful."
)


def get_gemini_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "your_gemini_api_key_here":
        raise HTTPException(
            status_code=500,
            detail="GEMINI_API_KEY is not configured in backend/.env",
        )
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version="v1beta"),
    )


def build_user_prompt(req: AnalyzeRequest) -> str:
    return (
        f"Source Mode: {req.source_mode}\n"
        f"Page Title: {req.page_title or 'Unknown'}\n"
        f"URL: {req.url or 'Unknown'}\n\n"
        f"Content:\n{req.content[:50000]}"
    )


def validate_with_single_retry(
    client: genai.Client,
    model_name: str,
    user_prompt: str,
    raw_text: str,
) -> tuple[PageAnalysisResponse, bool]:
    """Validate raw JSON against PageAnalysisResponse, retrying once on failure."""
    try:
        return PageAnalysisResponse.model_validate_json(raw_text), False
    except ValidationError as first_err:
        retry_prompt = (
            f"{user_prompt}\n\n"
            f"Your previous JSON output failed schema validation with this error:\n"
            f"{first_err}\n\n"
            f"Previous output:\n{raw_text}\n\n"
            f"Fix the JSON so it strictly matches the required schema."
        )
        retry_resp = client.models.generate_content(
            model=model_name,
            contents=retry_prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=PageAnalysisResponse,
                temperature=0.1,
            ),
        )
        return PageAnalysisResponse.model_validate_json(retry_resp.text), True


def sse_event(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


@app.get("/health")
def health_check():
    return {"status": "ok", "model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash")}


@app.post("/analyze", response_model=PageAnalysisResponse)
def analyze_content(req: AnalyzeRequest):
    client = get_gemini_client()
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    user_prompt = build_user_prompt(req)

    try:
        response = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=PageAnalysisResponse,
                temperature=0.2,
            ),
        )
        parsed, _ = validate_with_single_retry(
            client, model_name, user_prompt, response.text
        )
        return parsed
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent error: {exc}") from exc


@app.post("/analyze/stream")
def analyze_content_stream(req: AnalyzeRequest):
    client = get_gemini_client()
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    user_prompt = build_user_prompt(req)

    def event_generator():
        json_chunks: list[str] = []
        try:
            stream = client.models.generate_content_stream(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    response_mime_type="application/json",
                    response_schema=PageAnalysisResponse,
                    thinking_config=types.ThinkingConfig(include_thoughts=True),
                    temperature=0.2,
                ),
            )
            for chunk in stream:
                candidates = getattr(chunk, "candidates", None) or []
                if not candidates:
                    continue
                parts = getattr(candidates[0].content, "parts", None) or []
                for part in parts:
                    text = getattr(part, "text", None)
                    if not text:
                        continue
                    if getattr(part, "thought", False):
                        yield sse_event({"type": "thought", "text": text})
                    else:
                        json_chunks.append(text)
                        yield sse_event({"type": "chunk", "text": text})

            raw_json = "".join(json_chunks)
            parsed, retried = validate_with_single_retry(
                client, model_name, user_prompt, raw_json
            )
            yield sse_event(
                {
                    "type": "result",
                    "data": parsed.model_dump(),
                    "retried": retried,
                }
            )
        except Exception as exc:
            yield sse_event({"type": "error", "message": f"Agent error: {exc}"})

    return StreamingResponse(event_generator(), media_type="text/event-stream")
