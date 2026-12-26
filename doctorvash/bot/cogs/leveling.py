from __future__ import annotations

import io
import random
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks
from sqlalchemy import desc, select

from doctorvash.database.models import MemberLevel, RoleReward
from doctorvash.database.repositories import get_or_create_guild_config, parse_json_list
from doctorvash.persona import DEFAULT_LEVELUP_MESSAGE, format_permission_error, vash_embed
from doctorvash.services.dm_concierge import is_user_opted_out
from doctorvash.services.image_engine import render_rank_card_async
from doctorvash.services.tier_guard import is_guild_premium
from doctorvash.utils.formatter import render_template

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


def xp_needed_for_level(level: int) -> int:
    return 100 + (level * 75) + (level * level * 10)


class LevelingCog(commands.Cog):
    """Sistem Leveling & XP (Teks + Voice), Rank Card PNG, Papan Peringkat & Role Rewards."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.voice_xp_loop.start()

    async def cog_unload(self) -> None:
        self.voice_xp_loop.cancel()

    rolereward_group = app_commands.Group(
        name="rolereward",
        description="Atur hadiah lencana otomatis ketika mencapai derajat level tertentu.",
        guild_only=True,
    )

    async def _grant_xp(
        self,
        *,
        guild: discord.Guild,
        member: discord.Member,
        amount: int,
        is_voice: bool = False,
        fallback_channel: discord.TextChannel | None = None,
    ) -> None:
        now = datetime.now(UTC)
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(guild.id), name=guild.name)
            if not cfg.leveling_enabled:
                return
            premium = is_guild_premium(cfg)

            row = (
                await session.execute(
                    select(MemberLevel).where(
                        MemberLevel.guild_id == str(guild.id),
                        MemberLevel.user_id == str(member.id),
                    )
                )
            ).scalar_one_or_none()

            if row is None:
                row = MemberLevel(
                    guild_id=str(guild.id),
                    user_id=str(member.id),
                    username=member.display_name,
                    avatar_url=str(member.display_avatar.url),
                )
                session.add(row)
                await session.flush()

            if not is_voice and row.last_xp_at is not None:
                last_at = row.last_xp_at.replace(tzinfo=UTC) if row.last_xp_at.tzinfo is None else row.last_xp_at
                if (now - last_at).total_seconds() < max(5, int(cfg.xp_cooldown_sec or 45)):
                    return

            mult = cfg.xp_multiplier if premium else 1.0
            gained = max(1, int(round(amount * mult)))
            row.xp += gained
            row.total_xp += gained
            row.username = member.display_name
            row.avatar_url = str(member.display_avatar.url)
            if is_voice:
                row.voice_minutes += 1
            else:
                row.messages_count += 1
                row.last_xp_at = now

            leveled_up = False
            while row.xp >= xp_needed_for_level(row.level):
                row.xp -= xp_needed_for_level(row.level)
                row.level += 1
                leveled_up = True

            rewards: list[RoleReward] = []
            if leveled_up:
                rewards = list(
                    (
                        await session.execute(
                            select(RoleReward).where(
                                RoleReward.guild_id == str(guild.id),
                                RoleReward.level <= row.level,
                            )
                        )
                    ).scalars().all()
                )
            opted_out = await is_user_opted_out(session, str(member.id), str(guild.id)) if leveled_up else False
            await session.commit()

        if not leveled_up:
            return

        granted_roles: list[str] = []
        for reward in rewards:
            if reward.role_id.isdigit():
                role = guild.get_role(int(reward.role_id))
                if role and role not in member.roles:
                    try:
                        await member.add_roles(role, reason=f"Role Reward Derajat {reward.level}")
                        granted_roles.append(role.name)
                    except discord.Forbidden:
                        pass

        msg = render_template(
            cfg.levelup_message or DEFAULT_LEVELUP_MESSAGE,
            user=member.display_name,
            mention=member.mention,
            server=guild.name,
            membercount=guild.member_count or len(guild.members),
            level=row.level,
        )
        if granted_roles:
            msg += f"\n\n🎩 Lencana kehormatan disematkan: **{', '.join(granted_roles)}**"

        target_ch: discord.TextChannel | None = None
        if cfg.levelup_channel_id and cfg.levelup_channel_id.isdigit():
            ch = guild.get_channel(int(cfg.levelup_channel_id))
            if isinstance(ch, discord.TextChannel):
                target_ch = ch
        if target_ch is None:
            target_ch = fallback_channel

        if target_ch is not None:
            try:
                await target_ch.send(
                    embed=vash_embed(
                        f"⚜️ Kenaikan Derajat — Level {row.level}",
                        msg,
                        color_hex=cfg.embed_accent_color if premium else None,
                        is_premium=premium,
                    )
                )
            except Exception:
                pass

        if cfg.reward_dm_enabled and not opted_out and granted_roles:
            try:
                await member.send(
                    embed=vash_embed(
                        f"⚜️ Anugerah Lencana dari {guild.name}",
                        f"Selamat, Tuan/Nyonya **{member.display_name}**! Anda mencapai **Derajat Level {row.level}** "
                        f"dan dianugerahi lencana **{', '.join(granted_roles)}**.",
                        is_premium=premium,
                    )
                )
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return
        cfg = await self.bot.get_guild_config(message.guild.id, name=message.guild.name)
        if not cfg.leveling_enabled:
            return
        if message.content.startswith(cfg.prefix or "!"):
            return
        if str(message.channel.id) in set(parse_json_list(cfg.xp_ignored_channels_json)):
            return
        ignored_roles = set(parse_json_list(cfg.xp_ignored_roles_json))
        if any(str(r.id) in ignored_roles for r in message.author.roles):
            return

        low = max(1, min(cfg.xp_min, cfg.xp_max))
        high = max(low, max(cfg.xp_min, cfg.xp_max))
        amount = random.randint(low, high)
        ch = message.channel if isinstance(message.channel, discord.TextChannel) else None
        await self._grant_xp(guild=message.guild, member=message.author, amount=amount, fallback_channel=ch)

    @tasks.loop(minutes=1)
    async def voice_xp_loop(self) -> None:
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            cfg = await self.bot.get_guild_config(guild.id, name=guild.name)
            if not (cfg.leveling_enabled and cfg.voice_xp_enabled):
                continue
            for vc in guild.voice_channels:
                active_humans = [
                    m for m in vc.members if not m.bot and not m.voice.self_deaf and not m.voice.deaf  # type: ignore[union-attr]
                ]
                if len(active_humans) < 1:
                    continue
                for member in active_humans:
                    await self._grant_xp(guild=guild, member=member, amount=10, is_voice=True)

    @app_commands.command(name="rank", description="Tampilkan Kartu Derajat (Rank Card) milik Anda atau tamu lain.")
    @app_commands.guild_only()
    async def rank(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        if not interaction.guild:
            return
        target = member or (interaction.user if isinstance(interaction.user, discord.Member) else None)
        if target is None:
            return

        await interaction.response.defer()
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            premium = is_guild_premium(cfg)
            rows = (
                await session.execute(
                    select(MemberLevel)
                    .where(MemberLevel.guild_id == str(interaction.guild.id))
                    .order_by(desc(MemberLevel.total_xp))
                )
            ).scalars().all()

        rank_pos = 1
        current_xp = 0
        level = 0
        total_xp = 0
        for idx, r in enumerate(rows, start=1):
            if r.user_id == str(target.id):
                rank_pos = idx
                current_xp = r.xp
                level = r.level
                total_xp = r.total_xp
                break
        else:
            rank_pos = len(rows) + 1

        needed = xp_needed_for_level(level)
        png = await render_rank_card_async(
            username=target.display_name,
            level=level,
            rank=rank_pos,
            current_xp=current_xp,
            needed_xp=needed,
            total_xp=total_xp,
            font_family=cfg.rank_font_family,
            accent_color=cfg.rank_accent_color,
            is_premium=premium,
            bg_url=cfg.rank_bg_url,
            avatar_url=str(target.display_avatar.with_size(256).url),
        )
        file_obj = discord.File(io.BytesIO(png), filename="rank-vash.png")
        await interaction.followup.send(file=file_obj)

    @app_commands.command(name="leaderboard", description="Lihat papan peringkat kehormatan (Top 10 XP) di kediaman ini.")
    @app_commands.guild_only()
    async def leaderboard(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        async with self.bot.db.session() as session:
            rows = (
                await session.execute(
                    select(MemberLevel)
                    .where(MemberLevel.guild_id == str(interaction.guild.id))
                    .order_by(desc(MemberLevel.total_xp))
                    .limit(10)
                )
            ).scalars().all()
        if not rows:
            await interaction.response.send_message(
                "Belum ada catatan derajat kehormatan di kediaman ini, Tuan/Nyonya."
            )
            return
        lines = [
            f"`#{idx}` <@{r.user_id}> — **Derajat {r.level}** ({r.total_xp:,} XP)"
            for idx, r in enumerate(rows, start=1)
        ]
        await interaction.response.send_message(
            embed=vash_embed(f"⚜️ Papan Kehormatan — {interaction.guild.name}", "\n".join(lines))
        )

    @rolereward_group.command(name="add", description="(Admin) Tambahkan lencana otomatis pada level tertentu.")
    async def rolereward_add(
        self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 500], role: discord.Role
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(format_permission_error("Manage Roles"), ephemeral=True)
            return
        async with self.bot.db.session() as session:
            await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            existing = (
                await session.execute(
                    select(RoleReward).where(
                        RoleReward.guild_id == str(interaction.guild.id),
                        RoleReward.level == level,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    RoleReward(
                        guild_id=str(interaction.guild.id),
                        level=level,
                        role_id=str(role.id),
                        role_name=role.name,
                    )
                )
            else:
                existing.role_id = str(role.id)
                existing.role_name = role.name
            await session.commit()
        await interaction.response.send_message(
            f"🎩 Lencana **{role.name}** kini dianugerahkan otomatis saat mencapai **Level {level}**.",
            ephemeral=True,
        )

    @rolereward_group.command(name="remove", description="(Admin) Hapus hadiah lencana pada level tertentu.")
    async def rolereward_remove(self, interaction: discord.Interaction, level: int) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(format_permission_error("Manage Roles"), ephemeral=True)
            return
        async with self.bot.db.session() as session:
            row = (
                await session.execute(
                    select(RoleReward).where(
                        RoleReward.guild_id == str(interaction.guild.id),
                        RoleReward.level == level,
                    )
                )
            ).scalar_one_or_none()
            if row:
                await session.delete(row)
                await session.commit()
        await interaction.response.send_message(
            f"🕯️ Hadiah lencana untuk Level {level} telah dihapus.", ephemeral=True
        )

    @rolereward_group.command(name="list", description="Lihat daftar Role Rewards di kediaman ini.")
    async def rolereward_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        async with self.bot.db.session() as session:
            rows = (
                await session.execute(
                    select(RoleReward)
                    .where(RoleReward.guild_id == str(interaction.guild.id))
                    .order_by(RoleReward.level)
                )
            ).scalars().all()
        if not rows:
            await interaction.response.send_message("Belum ada hadiah lencana level yang ditetapkan.", ephemeral=True)
            return
        lines = [f"• **Level {r.level}** → <@&{r.role_id}>" for r in rows]
        await interaction.response.send_message(
            embed=vash_embed("🎩 Daftar Hadiah Lencana Level", "\n".join(lines)), ephemeral=True
        )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(LevelingCog(bot))
