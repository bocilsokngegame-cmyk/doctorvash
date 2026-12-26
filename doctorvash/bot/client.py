from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands

from doctorvash.config import Settings
from doctorvash.database.engine import DatabaseManager
from doctorvash.database.models import GuildConfig
from doctorvash.database.repositories import get_or_create_guild_config
from doctorvash.persona import ROYAL_SUITE_ACTIVATED_MESSAGE, vash_embed
from doctorvash.services.cache import CacheBus
from doctorvash.services.concierge_ai import ConciergeAIService
from doctorvash.services.dm_concierge import SlidingWindowDMRateLimiter
from doctorvash.services.tier_guard import is_guild_premium

logger = logging.getLogger("doctorvash.bot")

COG_EXTENSIONS = (
    "doctorvash.bot.cogs.welcome",
    "doctorvash.bot.cogs.roles",
    "doctorvash.bot.cogs.concierge_dm",
    "doctorvash.bot.cogs.moderation",
    "doctorvash.bot.cogs.automod",
    "doctorvash.bot.cogs.logging_cog",
    "doctorvash.bot.cogs.leveling",
    "doctorvash.bot.cogs.economy",
    "doctorvash.bot.cogs.social_fun",
    "doctorvash.bot.cogs.utility",
    "doctorvash.bot.cogs.social_feeds",
)


async def _dynamic_prefix(bot: DoctorVashBot, message: discord.Message) -> list[str]:
    if message.guild is None:
        return ["!"]
    cfg = await bot.get_guild_config(message.guild.id, name=message.guild.name)
    prefix = cfg.prefix or "!"
    return [prefix, f"<@{bot.user.id}> " if bot.user else "!"]


class DoctorVashBot(commands.Bot):
    """Master Butler Discord Bot for doctorvash."""

    def __init__(
        self,
        *,
        settings: Settings,
        db: DatabaseManager,
        cache_bus: CacheBus,
        dm_rate_limiter: SlidingWindowDMRateLimiter | None = None,
    ) -> None:
        intents = discord.Intents.all()
        super().__init__(
            command_prefix=_dynamic_prefix,
            intents=intents,
            help_command=None,
            case_insensitive=True,
        )
        self.settings = settings
        self.db = db
        self.cache_bus = cache_bus
        self.dm_rate_limiter = dm_rate_limiter or SlidingWindowDMRateLimiter()
        self.ai_service = ConciergeAIService(settings)
        self.invite_cache: dict[int, dict[str, int]] = {}
        self._cogs_loaded = False

    async def load_all_cogs(self) -> None:
        if self._cogs_loaded:
            return
        for ext in COG_EXTENSIONS:
            await self.load_extension(ext)
        self._cogs_loaded = True

    async def setup_hook(self) -> None:
        from doctorvash.bot.views.dm_optout import DMOptOutDynamicButton
        from doctorvash.bot.views.role_panels import (
            DynamicRoleButton,
            DynamicRoleSelect,
        )

        self.add_dynamic_items(DynamicRoleButton, DynamicRoleSelect, DMOptOutDynamicButton)
        await self.load_all_cogs()
        self.cache_bus.subscribe(self._on_bus_event)
        logger.info("Seluruh %d modul pelayan doctorvash berhasil dimuat.", len(COG_EXTENSIONS))

    async def on_ready(self) -> None:
        logger.info(
            "🕯️ Lentera menyala: doctorvash hadir sebagai %s (ID: %s).",
            self.user,
            self.user.id if self.user else "-",
        )
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="⚜️ Kediaman Megah | /help",
            )
        )

    async def get_guild_config(
        self,
        guild_id: int | str,
        *,
        name: str | None = None,
        icon_url: str | None = None,
    ) -> GuildConfig:
        async with self.db.session() as session:
            cfg = await get_or_create_guild_config(
                session,
                str(guild_id),
                name=name,
                icon_url=icon_url,
            )
            await session.commit()
            return cfg

    async def send_concierge_dm_to_user(
        self,
        *,
        user_id: int,
        guild_id: str,
        guild_name: str,
        title: str,
        content: str,
        use_embed: bool = True,
        is_premium: bool = False,
        accent_hex: str | None = None,
    ) -> None:
        from doctorvash.bot.views.dm_optout import build_optout_view

        user = self.get_user(user_id) or await self.fetch_user(user_id)
        view = build_optout_view(guild_id)
        if use_embed:
            embed = vash_embed(
                f"✉️ {title}",
                content,
                color_hex=accent_hex if is_premium else None,
                is_premium=is_premium,
                footer=f"Dikirim atas titah pengurus {guild_name}",
            )
            await user.send(embed=embed, view=view)
        else:
            await user.send(f"**{title}** — *{guild_name}*\n{content}", view=view)

    async def _on_bus_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if not self.is_ready():
            return
        if event_type == "premium_activated":
            await self._handle_premium_activated(payload)

    async def _handle_premium_activated(self, payload: dict[str, Any]) -> None:
        guild_id_raw = payload.get("guild_id")
        user_id_raw = payload.get("user_id")
        guild_name = payload.get("guild_name") or str(guild_id_raw)
        package_label = payload.get("package_label") or "Royal Suite"
        code_hint = payload.get("code_hint") or "VASH-****"

        msg = ROYAL_SUITE_ACTIVATED_MESSAGE.format(server=guild_name)
        embed = vash_embed(
            "⚜️ Aktivasi Royal Suite Berhasil",
            f"{msg}\n\n**Paket:** {package_label}\n**Kunci:** `{code_hint}`",
            is_premium=True,
        )

        # Notify buyer DM
        if user_id_raw and str(user_id_raw).isdigit():
            try:
                user = self.get_user(int(user_id_raw)) or await self.fetch_user(int(user_id_raw))
                await user.send(embed=embed)
            except Exception:
                pass

        # Notify guild welcome/system channel
        if guild_id_raw and str(guild_id_raw).isdigit():
            guild = self.get_guild(int(guild_id_raw))
            if guild is not None:
                cfg = await self.get_guild_config(guild.id, name=guild.name)
                ch_id = cfg.welcome_channel_id or (
                    str(guild.system_channel.id) if guild.system_channel else None
                )
                if ch_id and ch_id.isdigit():
                    ch = guild.get_channel(int(ch_id))
                    if isinstance(ch, discord.TextChannel):
                        try:
                            await ch.send(embed=embed)
                        except Exception:
                            pass

        # Log to Owner Discord ID
        if self.settings.owner_discord_id.isdigit():
            try:
                owner = self.get_user(int(self.settings.owner_discord_id)) or await self.fetch_user(
                    int(self.settings.owner_discord_id)
                )
                await owner.send(
                    embed=vash_embed(
                        "🗝️ Catatan Aktivasi Royal Suite",
                        (
                            f"Kediaman: **{guild_name}** (`{guild_id_raw}`)\n"
                            f"Penukar: <@{user_id_raw}> (`{user_id_raw}`)\n"
                            f"Paket: **{package_label}**\nKunci: `{code_hint}`"
                        ),
                        is_premium=True,
                    )
                )
            except Exception:
                pass

    @staticmethod
    def is_premium_cfg(cfg: GuildConfig) -> bool:
        return is_guild_premium(cfg)
