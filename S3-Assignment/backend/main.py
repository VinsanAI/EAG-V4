"""Entrypoint: starts the Telegram bot via long polling (zero ngrok/webhooks).

Run from S3-Assignment root:
    python -m backend.main
"""
import logging
from backend.bot.telegram_handler import build_application
from backend.config import get_settings

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
# Prevent httpx from logging full Telegram bot URLs containing TELEGRAM_BOT_TOKEN
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def main() -> None:
    settings = get_settings()
    app = build_application()
    print(
        f"Starting {settings.telegram_bot_name} "
        f"(model={settings.gemini_main_model}, fast={settings.gemini_fast_model}, "
        f"search={'tavily->ddgs' if settings.tavily_api_key else 'ddgs'})...",
        flush=True,
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
