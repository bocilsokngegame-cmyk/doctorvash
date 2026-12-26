from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord.ext import commands
from sqlalchemy import func, select

from doctorvash.database.models import Warning
from doctorvash.database.repositories import get_or_create_guild_config, parse_json_list
from doctorvash.persona import vash_embed
from doctorvash.services.tier_guard import is_guild_premium

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot

_INVITE_RE = re.compile(r"(?:discord\.gg|discord\.com/invite|discordapp\.com/invite)/[A-Za-z0-9-]+", re.I)
_LINK_RE = re.compile(r"https?://\S+", re.I)


class AutoModCog(commands.Cog):
    """Tata Tertib Otomatis: Anti-Spam, Anti-Link, Anti-Invite, Anti-Caps, Anti-Mention, Bad Words, Regex & Anti-Raid."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot
        self._msg_windows: dict[tuple[int, int], deque[float]] = defaultdict(deque)
        self._join_windows: dict[int, deque[float]] = defaultdict(deque)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        cfg = await self.bot.get_guild_config(member.guild.id, name=member.guild.name)
        if not (cfg.automod_enabled and cfg.anti_raid_enabled and is_guild_premium(cfg)):
            return

        now = time.monotonic()
        q = self._join_windows[member.guild.id]
        window = max(5, int(cfg.anti_raid_window_sec or 15))
        limit = max(3, int(cfg.anti_raid_join_limit or 8))
        while q and (now - q[0]) > window:
            q.popleft()
        q.append(now)

        if len(q) >= limit:
            try:
                await member.timeout(
                    timedelta(minutes=15),
                    reason="doctorvash Anti-Raid Protection (Royal Suite)",
                )
            except discord.Forbidden:
                pass
            if cfg.logging_enabled and cfg.mod_log_channel_id and cfg.mod_log_channel_id.isdigit():
                ch = member.guild.get_channel(int(cfg.mod_log_channel_id))
                if isinstance(ch, discord.TextChannel):
                    await ch.send(
                        embed=vash_embed(
                            "⚜️ Peringatan Anti-Raid Royal Suite",
                            f"Lonjakan kedatangan mendadak terdeteksi ({len(q)} tamu dalam {window} detik). "
                            f"Tamu {member.mention} dikenakan karantina sementara 15 menit.",
                            is_premium=True,
                        )
                    )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return
        if message.author.guild_permissions.manage_messages or message.author.guild_permissions.administrator:
            return

        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(message.guild.id), name=message.guild.name)
            premium = is_guild_premium(cfg)

            if not cfg.automod_enabled:
                await session.commit()
                return

            ignored_ch = set(parse_json_list(cfg.automod_ignored_channels_json))
            if str(message.channel.id) in ignored_ch:
                return
            ignored_roles = set(parse_json_list(cfg.automod_ignored_roles_json))
            if any(str(r.id) in ignored_roles for r in message.author.roles):
                return

            violation: str | None = None
            content = message.content or ""

            if cfg.anti_spam:
                now = time.monotonic()
                q = self._msg_windows[(message.guild.id, message.author.id)]
                while q and (now - q[0]) > 6.0:
                    q.popleft()
                q.append(now)
                if len(q) >= max(3, int(cfg.spam_threshold or 5)):
                    violation = "Pengiriman risalah beruntun (Spam)"

            if not violation and cfg.anti_invite and _INVITE_RE.search(content):
                violation = "Menyebarkan undangan kediaman lain (Anti-Invite)"

            if not violation and cfg.anti_link and _LINK_RE.search(content):
                violation = "Menyebarkan tautan eksternal (Anti-Link)"

            if not violation and cfg.anti_mass_mention:
                total_mentions = len(message.mentions) + len(message.role_mentions)
                if total_mentions >= max(2, int(cfg.mention_limit or 5)):
                    violation = "Penyebutan tamu secara massal (Anti-Mass Mention)"

            if not violation and cfg.anti_caps and len(content) >= 12:
                letters = [c for c in content if c.isalpha()]
                if letters:
                    pct = (sum(1 for c in letters if c.isupper()) / len(letters)) * 100
                    if pct >= max(50, int(cfg.caps_threshold or 75)):
                        violation = "Penggunaan huruf kapital berlebihan (Anti-Caps)"

            if not violation:
                bad_words = parse_json_list(cfg.bad_words_json)
                lowered = content.lower()
                for word in bad_words:
                    if word.lower() in lowered:
                        violation = "Penggunaan kosakata terlarang"
                        break

            if not violation and premium:
                regex_list = parse_json_list(cfg.automod_regex_json)
                for pattern in regex_list:
                    try:
                        if re.search(pattern, content, re.IGNORECASE):
                            violation = "Pelanggaran pola Regex Royal Suite"
                            break
                    except re.error:
                        continue

            if not violation:
                return

            try:
                await message.delete()
            except discord.Forbidden:
                pass

            session.add(
                Warning(
                    guild_id=str(message.guild.id),
                    user_id=str(message.author.id),
                    moderator_id=str(self.bot.user.id if self.bot.user else "0"),
                    reason=f"[Auto-Mod] {violation}",
                )
            )
            await session.commit()

            warn_count = (
                await session.execute(
                    select(func.count(Warning.id)).where(
                        Warning.guild_id == str(message.guild.id),
                        Warning.user_id == str(message.author.id),
                        Warning.active.is_(True),
                    )
                )
            ).scalar_one()

            escalation_note = ""
            if warn_count >= max(1, int(cfg.warn_threshold or 3)):
                action = (cfg.warn_action or "TIMEOUT").upper()
                try:
                    if action == "TIMEOUT":
                        mins = max(1, int(cfg.warn_timeout_minutes or 30))
                        await message.author.timeout(
                            timedelta(minutes=mins),
                            reason=f"Auto-Mod Eskalasi ({warn_count} peringatan)",
                        )
                        escalation_note = f"\n\n🕯️ Batas {cfg.warn_threshold} peringatan terlampaui; lentera suara Anda diredupkan selama {mins} menit."
                    elif action == "KICK":
                        await message.author.kick(reason=f"Auto-Mod Eskalasi ({warn_count} peringatan)")
                        escalation_note = "\n\n🕯️ Batas peringatan terlampaui; tamu telah diantar keluar gerbang."
                    elif action == "BAN":
                        await message.author.ban(reason=f"Auto-Mod Eskalasi ({warn_count} peringatan)")
                        escalation_note = "\n\n🕯️ Batas peringatan terlampaui; akses kediaman dicabut."
                except discord.Forbidden:
                    pass

            try:
                await message.channel.send(
                    embed=vash_embed(
                        "🕯️ Tata Tertib Kediaman (Auto-Mod)",
                        (
                            f"Mohon perhatian, Tuan/Nyonya {message.author.mention}. "
                            f"Risalah Anda telah saya rapikan karena: **{violation}**.\n"
                            f"Catatan peringatan aktif: **{warn_count}/{cfg.warn_threshold}**.{escalation_note}"
                        ),
                        is_premium=premium,
                    ),
                    delete_after=10,
                )
            except Exception:
                pass


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(AutoModCog(bot))
