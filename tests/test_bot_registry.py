from __future__ import annotations

import pytest

from doctorvash.bot.client import COG_EXTENSIONS, DoctorVashBot
from doctorvash.services.concierge_ai import ConciergeAIService
from doctorvash.utils.formatter import render_template


@pytest.mark.asyncio
async def test_bot_loads_all_cogs_and_registers_commands(test_settings, db_manager, cache_bus):
    bot = DoctorVashBot(settings=test_settings, db=db_manager, cache_bus=cache_bus)
    try:
        await bot.setup_hook()
        assert len(bot.cogs) == len(COG_EXTENSIONS) == 11

        top_level_names = {cmd.name for cmd in bot.tree.get_commands()}
        expected_commands = {
            "ban",
            "unban",
            "softban",
            "kick",
            "timeout",
            "mute",
            "unmute",
            "warn",
            "warnings",
            "clear",
            "slowmode",
            "lock",
            "unlock",
            "rank",
            "leaderboard",
            "rolereward",
            "balance",
            "daily",
            "give",
            "shop",
            "inventory",
            "rep",
            "marry",
            "divorce",
            "profile",
            "setbio",
            "hug",
            "pat",
            "slap",
            "poke",
            "cuddle",
            "kiss",
            "8ball",
            "coinflip",
            "dice",
            "slots",
            "ship",
            "meme",
            "quote",
            "serverinfo",
            "userinfo",
            "avatar",
            "poll",
            "remind",
            "afk",
            "embed",
            "dm",
            "role",
            "rolepanel",
            "customcmd",
            "feed",
            "premium",
            "ask",
            "help",
            "genkey",
            "revokekey",
        }
        missing = expected_commands - top_level_names
        assert not missing, f"Perintah belum terdaftar: {missing}"
        assert len(top_level_names) <= 100
    finally:
        await bot.close()


def test_template_formatter_handles_aliases_and_unknown_braces():
    out = render_template(
        "Halo {user} ({mention}) di {server}, tamu ke-{memberCount} oleh {inviter} | {tidak_ada}",
        user="Vash",
        mention="<@1>",
        server="Istana Noir",
        membercount=99,
        inviter="Resepsionis",
    )
    assert "Halo Vash (<@1>) di Istana Noir, tamu ke-99 oleh Resepsionis | {tidak_ada}" == out


@pytest.mark.asyncio
async def test_concierge_ai_stays_in_character(test_settings):
    ai = ConciergeAIService(test_settings)
    reply = await ai.reply("Bagaimana cara membeli Royal Suite?", user_display="Nyonya Aura")
    assert "Tuan/Nyonya" in reply
    assert "Royal Suite" in reply
    assert "/redeem" in reply
