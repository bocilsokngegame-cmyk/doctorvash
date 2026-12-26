from __future__ import annotations

# ruff: noqa: E402
from bootstrap import ensure_runtime_dependencies

ensure_runtime_dependencies()

import asyncio
import sys

from doctorvash.config import load_settings
from main import _configure_console_utf8, _run_services


def run_bot_only() -> None:
    """Dedicated Wispbyte/Pterodactyl entrypoint for the Discord Bot."""
    _configure_console_utf8()
    settings = load_settings()
    try:
        asyncio.run(_run_services(settings, "bot"))
    except KeyboardInterrupt:
        print("\n🕯️ Lentera dipadamkan dengan takzim. Sampai jumpa, Tuan/Nyonya.")
        sys.exit(0)


if __name__ == "__main__":
    run_bot_only()
