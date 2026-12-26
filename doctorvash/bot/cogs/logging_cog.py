from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord.ext import commands

from doctorvash.persona import vash_embed
from doctorvash.services.tier_guard import is_guild_premium

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


class AuditLoggingCog(commands.Cog):
    """Pencatatan lengkap: pesan dihapus/diedit, anggota, role, saluran & aktivitas voice."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def _dispatch_log(
        self,
        guild: discord.Guild,
        channel_attr: str,
        title: str,
        description: str,
        *,
        avatar_url: str | None = None,
    ) -> None:
        cfg = await self.bot.get_guild_config(guild.id, name=guild.name)
        if not cfg.logging_enabled:
            return
        ch_id = getattr(cfg, channel_attr, None)
        if not ch_id or not str(ch_id).isdigit():
            return
        channel = guild.get_channel(int(ch_id))
        if not isinstance(channel, discord.TextChannel):
            return
        premium = is_guild_premium(cfg)
        emb = vash_embed(
            title,
            description,
            color_hex=cfg.embed_accent_color if premium else None,
            is_premium=premium,
            thumbnail_url=avatar_url,
        )
        try:
            await channel.send(embed=emb)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot:
            return
        content = (message.content or "*[Tidak ada teks / lampiran]*")[:1200]
        await self._dispatch_log(
            message.guild,
            "msg_log_channel_id",
            "🕯️ Risalah Dihapus",
            f"**Pengirim:** {message.author.mention} (`{message.author.id}`)\n"
            f"**Serambi:** {message.channel.mention}\n"
            f"**Isi Risalah:**\n> {content}",
        )

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if before.guild is None or before.author.bot or before.content == after.content:
            return
        await self._dispatch_log(
            before.guild,
            "msg_log_channel_id",
            "🕯️ Risalah Disunting",
            f"**Pengirim:** {before.author.mention}\n**Serambi:** {before.channel.mention}\n"
            f"**Sebelum:** {(before.content or '-')[:500]}\n"
            f"**Sesudah:** {(after.content or '-')[:500]}",
        )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        await self._dispatch_log(
            member.guild,
            "member_log_channel_id",
            "🗝️ Tamu Memasuki Kediaman",
            f"**Tamu:** {member.mention} (`{member.id}`)\n"
            f"**Total Jiwa Kini:** {member.guild.member_count or len(member.guild.members)}",
            avatar_url=str(member.display_avatar.url),
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self._dispatch_log(
            member.guild,
            "member_log_channel_id",
            "🕯️ Tamu Meninggalkan Kediaman",
            f"**Tamu:** **{member.display_name}** (`{member.id}`)\n"
            f"**Sisa Jiwa:** {member.guild.member_count or len(member.guild.members)}",
            avatar_url=str(member.display_avatar.url),
        )

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if before.roles == after.roles:
            return
        added = [r.mention for r in after.roles if r not in before.roles]
        removed = [r.mention for r in before.roles if r not in after.roles]
        parts = [f"**Tamu:** {after.mention}"]
        if added:
            parts.append(f"**Lencana Disematkan:** {', '.join(added)}")
        if removed:
            parts.append(f"**Lencana Dilepas:** {', '.join(removed)}")
        await self._dispatch_log(
            after.guild,
            "role_log_channel_id",
            "🎩 Perubahan Lencana Tamu",
            "\n".join(parts),
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        await self._dispatch_log(
            channel.guild,
            "channel_log_channel_id",
            "🗝️ Ruangan Baru Dibuka",
            f"**Saluran:** {channel.mention} (`{channel.name}`)",
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        await self._dispatch_log(
            channel.guild,
            "channel_log_channel_id",
            "🕯️ Ruangan Ditutup",
            f"**Saluran:** `{channel.name}` (`{channel.id}`)",
        )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if member.bot or before.channel == after.channel:
            return
        if before.channel is None and after.channel is not None:
            desc = f"{member.mention} memasuki ruang suara **{after.channel.name}**."
        elif before.channel is not None and after.channel is None:
            desc = f"{member.mention} meninggalkan ruang suara **{before.channel.name}**."
        else:
            desc = f"{member.mention} berpindah dari **{before.channel.name}** menuju **{after.channel.name}**."  # type: ignore[union-attr]
        await self._dispatch_log(
            member.guild,
            "voice_log_channel_id",
            "🕯️ Catatan Ruang Suara",
            desc,
        )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(AuditLoggingCog(bot))
