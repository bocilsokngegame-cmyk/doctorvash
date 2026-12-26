from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import select

from doctorvash.database.models import Warning
from doctorvash.database.repositories import get_or_create_guild_config
from doctorvash.persona import (
    MOD_ACTION_TEMPLATES,
    format_permission_error,
    vash_embed,
)
from doctorvash.services.dm_concierge import is_user_opted_out
from doctorvash.services.tier_guard import is_guild_premium

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


class ModerationCog(commands.Cog):
    """Moderasi penuh: ban, unban, softban, kick, timeout/mute, unmute, warn, clear, slowmode, lock/unlock."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def _send_mod_dm_and_log(
        self,
        guild: discord.Guild,
        target: discord.abc.User,
        moderator: discord.abc.User,
        action_title: str,
        description: str,
    ) -> None:
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(guild.id), name=guild.name)
            premium = is_guild_premium(cfg)
            opted_out = await is_user_opted_out(session, str(target.id), str(guild.id))
            await session.commit()

        emb = vash_embed(
            f"🕯️ {action_title} — {guild.name}",
            description,
            color_hex=cfg.embed_accent_color if premium else None,
            is_premium=premium,
            footer=f"Penjaga Tata Tertib: {moderator}",
        )

        if cfg.mod_dm_enabled and not opted_out and not getattr(target, "bot", False):
            try:
                await target.send(embed=emb)
            except Exception:
                pass

        if cfg.logging_enabled and cfg.mod_log_channel_id and cfg.mod_log_channel_id.isdigit():
            ch = guild.get_channel(int(cfg.mod_log_channel_id))
            if isinstance(ch, discord.TextChannel):
                try:
                    await ch.send(embed=emb)
                except Exception:
                    pass

    @app_commands.command(name="ban", description="Antar anggota keluar gerbang utama secara permanen.")
    @app_commands.guild_only()
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Pelanggaran tata tertib kediaman",
        delete_days: app_commands.Range[int, 0, 7] = 0,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.ban_members:
            await interaction.response.send_message(
                format_permission_error("Ban Members"), ephemeral=True
            )
            return
        if member == interaction.user or member.top_role >= interaction.user.top_role:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Tata krama melarang saya menindak tamu dengan kedudukan setara atau lebih tinggi.",
                ephemeral=True,
            )
            return
        desc = MOD_ACTION_TEMPLATES["ban"].format(user=member.display_name, reason=reason)
        await self._send_mod_dm_and_log(interaction.guild, member, interaction.user, "Pengasingan (Ban)", desc)
        try:
            await member.ban(reason=f"{interaction.user}: {reason}", delete_message_days=delete_days)
            await interaction.response.send_message(embed=vash_embed("🕯️ Gerbang Ditutup", desc))
        except discord.Forbidden:
            await interaction.response.send_message(format_permission_error("Ban Members (Bot)"), ephemeral=True)

    @app_commands.command(name="unban", description="Cabut pengasingan (unban) pengguna berdasarkan User ID.")
    @app_commands.guild_only()
    async def unban(
        self,
        interaction: discord.Interaction,
        user_id: str,
        reason: str = "Pengampunan pengurus kediaman",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.ban_members:
            await interaction.response.send_message(
                format_permission_error("Ban Members"), ephemeral=True
            )
            return
        if not user_id.isdigit():
            await interaction.response.send_message("Mohon masukkan User ID numerik yang sah.", ephemeral=True)
            return
        target = discord.Object(id=int(user_id))
        try:
            await interaction.guild.unban(target, reason=f"{interaction.user}: {reason}")
            desc = MOD_ACTION_TEMPLATES["unban"].format(user=user_id, reason=reason)
            await interaction.response.send_message(embed=vash_embed("🗝️ Pengampunan Dicatat", desc))
        except discord.NotFound:
            await interaction.response.send_message("Pengguna tersebut tidak tercatat dalam daftar pengasingan.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message(format_permission_error("Ban Members (Bot)"), ephemeral=True)

    @app_commands.command(name="softban", description="Ban lalu unban seketika untuk membersihkan pesan terakhir pengguna.")
    @app_commands.guild_only()
    async def softban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Pembersihan jejak risalah",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.ban_members:
            await interaction.response.send_message(format_permission_error("Ban Members"), ephemeral=True)
            return
        desc = MOD_ACTION_TEMPLATES["softban"].format(user=member.display_name, reason=reason)
        await self._send_mod_dm_and_log(interaction.guild, member, interaction.user, "Penertiban Ringan (Softban)", desc)
        try:
            await member.ban(reason=f"Softban by {interaction.user}: {reason}", delete_message_days=1)
            await interaction.guild.unban(member, reason="Softban release")
            await interaction.response.send_message(embed=vash_embed("🕯️ Penertiban Selesai", desc))
        except discord.Forbidden:
            await interaction.response.send_message(format_permission_error("Ban Members (Bot)"), ephemeral=True)

    @app_commands.command(name="kick", description="Antar anggota keluar gerbang kediaman.")
    @app_commands.guild_only()
    async def kick(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Pelanggaran etika ruang jamuan",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.kick_members:
            await interaction.response.send_message(format_permission_error("Kick Members"), ephemeral=True)
            return
        if member.top_role >= interaction.user.top_role:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Kedudukan target setara atau lebih tinggi dari Anda.",
                ephemeral=True,
            )
            return
        desc = MOD_ACTION_TEMPLATES["kick"].format(user=member.display_name, reason=reason)
        await self._send_mod_dm_and_log(interaction.guild, member, interaction.user, "Pengeluaran Tamu (Kick)", desc)
        try:
            await member.kick(reason=f"{interaction.user}: {reason}")
            await interaction.response.send_message(embed=vash_embed("🕯️ Tamu Diantar Keluar", desc))
        except discord.Forbidden:
            await interaction.response.send_message(format_permission_error("Kick Members (Bot)"), ephemeral=True)

    async def _do_timeout(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        minutes: int,
        reason: str,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.moderate_members:
            await interaction.response.send_message(format_permission_error("Moderate Members"), ephemeral=True)
            return
        duration = timedelta(minutes=minutes)
        desc = MOD_ACTION_TEMPLATES["timeout"].format(
            user=member.display_name, duration=f"{minutes} menit", reason=reason
        )
        try:
            await member.timeout(duration, reason=f"{interaction.user}: {reason}")
            await self._send_mod_dm_and_log(interaction.guild, member, interaction.user, "Redupkan Suara (Timeout)", desc)
            await interaction.response.send_message(embed=vash_embed("🕯️ Ketenteraman Dijaga", desc))
        except discord.Forbidden:
            await interaction.response.send_message(format_permission_error("Moderate Members (Bot)"), ephemeral=True)

    @app_commands.command(name="timeout", description="Redupkan suara anggota sementara waktu (timeout).")
    @app_commands.guild_only()
    async def timeout_cmd(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        minutes: app_commands.Range[int, 1, 40320] = 30,
        reason: str = "Menjaga ketenangan aula",
    ) -> None:
        await self._do_timeout(interaction, member, minutes, reason)

    @app_commands.command(name="mute", description="Alias timeout: bisukan anggota sementara.")
    @app_commands.guild_only()
    async def mute_cmd(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        minutes: app_commands.Range[int, 1, 40320] = 30,
        reason: str = "Menjaga ketenangan aula",
    ) -> None:
        await self._do_timeout(interaction, member, minutes, reason)

    @app_commands.command(name="unmute", description="Pulihkan kembali hak bicara anggota dari timeout.")
    @app_commands.guild_only()
    async def unmute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Masa tenang berakhir",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.moderate_members:
            await interaction.response.send_message(format_permission_error("Moderate Members"), ephemeral=True)
            return
        try:
            await member.timeout(None, reason=f"{interaction.user}: {reason}")
            desc = MOD_ACTION_TEMPLATES["unmute"].format(user=member.display_name, reason=reason)
            await self._send_mod_dm_and_log(interaction.guild, member, interaction.user, "Suara Dipulihkan", desc)
            await interaction.response.send_message(embed=vash_embed("🕯️ Kesunyian Berakhir", desc))
        except discord.Forbidden:
            await interaction.response.send_message(format_permission_error("Moderate Members (Bot)"), ephemeral=True)

    @app_commands.command(name="warn", description="Catat peringatan resmi untuk anggota.")
    @app_commands.guild_only()
    async def warn(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Tata krama ruang jamuan",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.moderate_members:
            await interaction.response.send_message(format_permission_error("Moderate Members"), ephemeral=True)
            return
        async with self.bot.db.session() as session:
            session.add(
                Warning(
                    guild_id=str(interaction.guild.id),
                    user_id=str(member.id),
                    moderator_id=str(interaction.user.id),
                    reason=reason,
                )
            )
            await session.commit()
            total = (
                await session.execute(
                    select(Warning).where(
                        Warning.guild_id == str(interaction.guild.id),
                        Warning.user_id == str(member.id),
                        Warning.active.is_(True),
                    )
                )
            ).scalars().all()
        desc = MOD_ACTION_TEMPLATES["warn"].format(user=member.display_name, reason=reason)
        desc += f"\n\n*Total catatan peringatan aktif: **{len(total)}***"
        await self._send_mod_dm_and_log(interaction.guild, member, interaction.user, "Catatan Peringatan", desc)
        await interaction.response.send_message(embed=vash_embed("🕯️ Peringatan Dicatat", desc))

    @app_commands.command(name="warnings", description="Lihat atau bersihkan catatan peringatan anggota.")
    @app_commands.guild_only()
    async def warnings(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        clear_all: bool = False,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        async with self.bot.db.session() as session:
            rows = (
                await session.execute(
                    select(Warning).where(
                        Warning.guild_id == str(interaction.guild.id),
                        Warning.user_id == str(member.id),
                        Warning.active.is_(True),
                    )
                )
            ).scalars().all()
            if clear_all:
                if not interaction.user.guild_permissions.moderate_members:
                    await interaction.response.send_message(
                        format_permission_error("Moderate Members"), ephemeral=True
                    )
                    return
                for row in rows:
                    row.active = False
                await session.commit()
                await interaction.response.send_message(
                    f"🗝️ Seluruh catatan peringatan milik **{member.display_name}** ({len(rows)} berkas) telah diputihkan."
                )
                return

        if not rows:
            await interaction.response.send_message(
                f"Tuan/Nyonya **{member.display_name}** memiliki buku catatan yang bersih tanpa noda peringatan."
            )
            return
        lines = [
            f"`#{w.id}` • {w.reason} *(oleh <@{w.moderator_id}>)*"
            for w in rows[:15]
        ]
        await interaction.response.send_message(
            embed=vash_embed(f"🕯️ Buku Peringatan — {member.display_name}", "\n".join(lines))
        )

    @app_commands.command(name="clear", description="Bersihkan risalah di serambi berdasarkan jumlah, pengguna, bot, atau kata.")
    @app_commands.guild_only()
    async def clear(
        self,
        interaction: discord.Interaction,
        amount: app_commands.Range[int, 1, 100] = 10,
        user: discord.Member | None = None,
        bots_only: bool = False,
        keyword: str | None = None,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_messages:
            await interaction.response.send_message(
                format_permission_error("Manage Messages"), ephemeral=True
            )
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            return

        await interaction.response.defer(ephemeral=True)

        def _check(msg: discord.Message) -> bool:
            if user is not None and msg.author.id != user.id:
                return False
            if bots_only and not msg.author.bot:
                return False
            if keyword and keyword.lower() not in (msg.content or "").lower():
                return False
            return True

        try:
            deleted = await interaction.channel.purge(limit=amount, check=_check)
            desc = MOD_ACTION_TEMPLATES["clear"].format(count=len(deleted))
            await interaction.followup.send(desc, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(format_permission_error("Manage Messages (Bot)"), ephemeral=True)

    @app_commands.command(name="slowmode", description="Atur jeda waktu antar-risalah di saluran ini.")
    @app_commands.guild_only()
    async def slowmode(
        self,
        interaction: discord.Interaction,
        seconds: app_commands.Range[int, 0, 21600] = 0,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message(format_permission_error("Manage Channels"), ephemeral=True)
            return
        if isinstance(interaction.channel, discord.TextChannel):
            await interaction.channel.edit(slowmode_delay=seconds)
            desc = MOD_ACTION_TEMPLATES["slowmode"].format(seconds=seconds)
            await interaction.response.send_message(embed=vash_embed("🕯️ Tempo Serambi Diatur", desc))

    @app_commands.command(name="lock", description="Kunci ruang jamuan sehingga tamu tidak dapat mengirim risalah.")
    @app_commands.guild_only()
    async def lock(
        self,
        interaction: discord.Interaction,
        reason: str = "Penjagaan ketertiban sementara",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message(format_permission_error("Manage Channels"), ephemeral=True)
            return
        if isinstance(interaction.channel, discord.TextChannel):
            overwrite = interaction.channel.overwrites_for(interaction.guild.default_role)
            overwrite.send_messages = False
            await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
            desc = MOD_ACTION_TEMPLATES["lock"].format(reason=reason)
            await interaction.response.send_message(embed=vash_embed("🗝️ Pintu Dikunci", desc))

    @app_commands.command(name="unlock", description="Buka kembali kunci ruang jamuan.")
    @app_commands.guild_only()
    async def unlock(self, interaction: discord.Interaction) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message(format_permission_error("Manage Channels"), ephemeral=True)
            return
        if isinstance(interaction.channel, discord.TextChannel):
            overwrite = interaction.channel.overwrites_for(interaction.guild.default_role)
            overwrite.send_messages = None
            await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=overwrite)
            desc = MOD_ACTION_TEMPLATES["unlock"]
            await interaction.response.send_message(embed=vash_embed("🗝️ Pintu Dibuka", desc))


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(ModerationCog(bot))
