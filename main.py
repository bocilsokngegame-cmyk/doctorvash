from __future__ import annotations

# ruff: noqa: E402
from bootstrap import ensure_runtime_dependencies

ensure_runtime_dependencies()

import argparse
import asyncio
import logging
import os
import sys

import uvicorn

from doctorvash.bot.client import DoctorVashBot
from doctorvash.config import Settings, load_settings
from doctorvash.database.engine import DatabaseManager
from doctorvash.services.cache import CacheBus
from doctorvash.services.dm_concierge import SlidingWindowDMRateLimiter
from doctorvash.services.redeem_service import generate_redeem_code
from doctorvash.web.app import create_web_app


def _configure_console_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def _detect_default_mode(settings: Settings) -> str:
    if settings.run_mode in {"all", "bot", "web"} and os.getenv("RUN_MODE"):
        return settings.run_mode
    if os.getenv("P_SERVER_UUID") or os.getenv("PTERODACTYL_CONTAINER_TIMEZONE") or os.getenv("WISPBYTE"):
        return "bot"
    return "all"


async def _cli_generate_key(settings: Settings, days: int, note: str | None) -> None:
    db = DatabaseManager(settings.database_url)
    await db.init_db(seed_demo=settings.demo_mode)
    try:
        async with db.session() as session:
            plaintext, record = await generate_redeem_code(
                session,
                created_by_user_id=settings.owner_discord_id or "CLI_OWNER",
                duration_days=days,
                note=note,
            )
        print("🗝️ Kunci Emas Royal Suite diterbitkan:")
        print(f"   Kode   : {plaintext}")
        print(f"   Paket  : {record.package_label}")
        print(f"   Petunjuk: {record.code_hint}")
    finally:
        await db.close()


async def _run_services(settings: Settings, mode: str) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("doctorvash.main")

    db = DatabaseManager(settings.database_url)
    await db.init_db(seed_demo=settings.demo_mode)

    cache_bus = CacheBus(settings.redis_url)
    await cache_bus.start()
    dm_limiter = SlidingWindowDMRateLimiter()

    run_bot = mode in {"all", "bot"}
    run_web = mode in {"all", "web"}

    if run_bot and not settings.discord_token:
        if mode == "bot":
            logger.error("DISCORD_TOKEN kosong di .env; tidak dapat menyalakan Bot Discord.")
            await cache_bus.close()
            await db.close()
            return
        logger.warning(
            "🕯️ DISCORD_TOKEN belum diisi di .env — menjalankan Web Dashboard Noir Concierge saja."
        )
        run_bot = False

    bot = (
        DoctorVashBot(
            settings=settings,
            db=db,
            cache_bus=cache_bus,
            dm_rate_limiter=dm_limiter,
        )
        if run_bot
        else None
    )

    tasks_to_run = []

    if run_web:
        app = create_web_app(
            settings=settings,
            db=db,
            cache_bus=cache_bus,
            bot=bot,
            dm_rate_limiter=dm_limiter,
        )
        uv_cfg = uvicorn.Config(
            app,
            host=settings.web_host,
            port=settings.web_port,
            log_level="info",
        )
        server = uvicorn.Server(uv_cfg)
        logger.info(
            "🏛️ Noir Concierge Web Dashboard berjalan di http://127.0.0.1:%d",
            settings.web_port,
        )
        tasks_to_run.append(server.serve())

    if bot is not None:
        tasks_to_run.append(bot.start(settings.discord_token))

    try:
        if tasks_to_run:
            await asyncio.gather(*tasks_to_run)
    finally:
        if bot is not None and not bot.is_closed():
            await bot.close()
        await cache_bus.close()
        await db.close()


def main() -> None:
    _configure_console_utf8()
    settings = load_settings()
    default_mode = _detect_default_mode(settings)

    parser = argparse.ArgumentParser(
        prog="doctorvash",
        description="doctorvash — Discord Bot & Noir Concierge Web Dashboard (100% Python)",
    )
    parser.add_argument(
        "--mode",
        choices=["all", "bot", "web"],
        default=default_mode,
        help="Pilih layanan yang dijalankan: all, bot, atau web.",
    )
    parser.add_argument(
        "--gen-key",
        action="store_true",
        help="Terbitkan kode redeem Royal Suite sekali pakai dari CLI.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Durasi paket untuk --gen-key (30, 90, 365, atau 0 untuk Lifetime).",
    )
    parser.add_argument(
        "--note",
        type=str,
        default=None,
        help="Catatan opsional pada kode redeem.",
    )
    args = parser.parse_args()

    try:
        if args.gen_key:
            asyncio.run(_cli_generate_key(settings, args.days, args.note))
        else:
            asyncio.run(_run_services(settings, args.mode))
    except KeyboardInterrupt:
        print("\n🕯️ Lentera dipadamkan dengan takzim. Sampai jumpa, Tuan/Nyonya.")


if __name__ == "__main__":
    main()
