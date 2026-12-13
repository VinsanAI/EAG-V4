import os
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from main import (
    AnalyzeRequest,
    PageAnalysisResponse,
    SYSTEM_INSTRUCTION,
    build_user_prompt,
    validate_with_single_retry,
)

load_dotenv()

BASELINE_TASKS = [
    AnalyzeRequest(
        source_mode="page",
        page_title="Team Sync Notes",
        content=(
            "Meeting notes: Alex will finalize the Q3 budget by Friday. "
            "Priya needs to review the API PR before Wednesday EOD. "
            "We decided to postpone the mobile redesign to next sprint."
        ),
    ),
    AnalyzeRequest(
        source_mode="selection",
        page_title="GitHub Issue #42",
        content=(
            "Bug: Login button stays disabled after password reset. "
            "Steps to reproduce: 1. Reset password. 2. Return to /login. "
            "Expected: Button enabled. Fix needed in auth.js before release."
        ),
    ),
    AnalyzeRequest(
        source_mode="page",
        page_title="Python 3.13 Release Highlights",
        content=(
            "Python 3.13 introduces an improved interactive interpreter with color "
            "support, an experimental free-threaded build mode, and a basic JIT "
            "compiler. Error messages continue to be more descriptive."
        ),
    ),
    AnalyzeRequest(
        source_mode="section",
        page_title="Client Email",
        content=(
            "Hi team, please send over the updated invoice by Thursday 5 PM, "
            "and confirm whether the staging environment is ready for UAT."
        ),
    ),
]

MODELS = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]


def run_benchmark():
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set in backend/.env")

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(api_version="v1beta", timeout=30000),
    )
    rows = []

    for model in MODELS:
        successes = 0
        valid_json = 0
        latencies = []

        for task in BASELINE_TASKS:
            print(f"[{model}] Running: {task.page_title}...", flush=True)
            prompt = build_user_prompt(task)
            start = time.perf_counter()
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=PageAnalysisResponse,
                        temperature=0.2,
                    ),
                )
                validate_with_single_retry(client, model, prompt, resp.text)
                successes += 1
                valid_json += 1
            except Exception as exc:
                print(f"[{model}] Task failed: {exc}")
            finally:
                latencies.append(time.perf_counter() - start)

        n = len(BASELINE_TASKS)
        avg_lat = sum(latencies) / n
        rows.append(
            f"| `{model}` | {successes}/{n} ({successes/n:.0%}) | "
            f"{valid_json}/{n} ({valid_json/n:.0%}) | {avg_lat:.2f}s | Free tier / ~$0.00 |"
        )

    table = "\n".join(
        [
            "| Model | Success Rate | Valid-JSON Rate | Avg Latency | Est. Cost |",
            "|---|---|---|---|---|",
            *rows,
        ]
    )
    print("\n" + table + "\n")


if __name__ == "__main__":
    run_benchmark()
