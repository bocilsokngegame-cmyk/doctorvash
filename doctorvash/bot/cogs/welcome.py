from __future__ import annotations

import asyncio
import io
import logging
from typing import TYPE_CHECKING

import discord
from discord.ext import commands
from sqlalchemy import select

from doctorvash.database.models import MemberStickyRole
from doctorvash.database.repositories import dump_json_list, get_or_create_guild_config, parse_json_list
from doctorvash.persona import DEFAULT_WELCOME_DM_MESSAGE, vash_embed
from doctorvash.services.dm_concierge import is_user_opted_out
from doctorvash.services.image_engine import render_welcome_card_async
from doctorvash.services.tier_guard import is_guild_premium
from doctorvash.utils.formatter import render_template

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot

logger = logging.getLogger("doctorvash.welcome")


class WelcomeCog(commands.Cog):
    """Sambutan, Perpisahan, Custom Image Card, Auto-Role, Sticky Roles & Welcome DM."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def _sync_guild_invites(self, guild: discord.Guild) -> None:
        try:
            invites = await guild.invites()
            self.bot.invite_cache[guild.id] = {inv.code: inv.uses or 0 for inv in invites}
        except Exception:
            pass

    async def _resolve_inviter_name(self, member: discord.Member) -> str:
        guild = member.guild
        old_map = self.bot.invite_cache.get(guild.id, {})
        inviter_name = "Pintu Utama"
        try:
            new_invites = await guild.invites()
            for inv in new_invites:
                prev_uses = old_map.get(inv.code, 0)
                if (inv.uses or 0) > prev_uses and inv.inviter is not None:
                    inviter_name = inv.inviter.display_name
                    break
            self.bot.invite_cache[guild.id] = {inv.code: inv.uses or 0 for inv in new_invites}
        except Exception:
            pass
        return inviter_name

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        for guild in self.bot.guilds:
            await self._sync_guild_invites(guild)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._sync_guild_invites(guild)

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        if invite.guild:
            await self._sync_guild_invites(invite.guild)  # type: ignore[arg-type]

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        guild = member.guild
        inviter_name = await self._resolve_inviter_name(member)

        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(guild.id), name=guild.name)
            premium = is_guild_premium(cfg)

            sticky_row = (
                await session.execute(
                    select(MemberStickyRole).where(
                        MemberStickyRole.guild_id == str(guild.id),
                        MemberStickyRole.user_id == str(member.id),
                    )
                )
            ).scalar_one_or_none()
            sticky_ids = parse_json_list(sticky_row.role_ids_json) if sticky_row else []
            await session.commit()

        # 1. Sticky Roles restoration (Role Persistence)
        if cfg.sticky_roles_enabled and sticky_ids and not member.bot:
            roles_to_restore = [
                guild.get_role(int(rid))
                for rid in sticky_ids
                if rid.isdigit()
            ]
            valid_roles = [
                r for r in roles_to_restore
                if r is not None and not r.managed and r < guild.me.top_role
            ]
            if valid_roles:
                try:
                    await member.add_roles(*valid_roles, reason="doctorvash Role Persistence (Sticky Roles)")
                except discord.Forbidden:
                    pass

        # 2. Auto-Role (Human Tamu vs Bot Pelayan Otomatis with optional delay)
        if cfg.auto_role_enabled:
            target_ids = (
                parse_json_list(cfg.auto_role_bot_ids)
                if member.bot
                else parse_json_list(cfg.auto_role_human_ids)
            )
            if target_ids:
                delay = max(0, min(300, int(cfg.auto_role_delay_sec or 0)))
                if delay > 0 and not member.bot:
                    await asyncio.sleep(delay)
                roles = [
                    guild.get_role(int(rid))
                    for rid in target_ids
                    if rid.isdigit()
                ]
                valid = [r for r in roles if r is not None and r < guild.me.top_role]
                if valid:
                    try:
                        await member.add_roles(*valid, reason="doctorvash Auto-Role Kediaman")
                    except discord.Forbidden:
                        pass

        # 3. Welcome Channel Message + Custom PNG Card
        if cfg.welcome_enabled and cfg.welcome_channel_id and cfg.welcome_channel_id.isdigit():
            ch = guild.get_channel(int(cfg.welcome_channel_id))
            if isinstance(ch, discord.TextChannel):
                text = render_template(
                    cfg.welcome_message,
                    user=member.display_name,
                    mention=member.mention,
                    server=guild.name,
                    membercount=guild.member_count or len(guild.members),
                    inviter=inviter_name,
                )
                file_obj: discord.File | None = None
                if cfg.welcome_use_card:
                    try:
                        png_bytes = await render_welcome_card_async(
                            username=member.display_name,
                            server_name=guild.name,
                            member_count=guild.member_count or len(guild.members),
                            title_template=cfg.welcome_card_title,
                            subtitle_template=cfg.welcome_card_subtitle,
                            font_family=cfg.welcome_font_family,
                            text_color=cfg.welcome_text_color,
                            frame_color=cfg.welcome_frame_color,
                            is_premium=premium,
                            is_goodbye=False,
                            bg_url=cfg.welcome_bg_url,
                            avatar_url=str(member.display_avatar.with_size(256).url),
                        )
                        file_obj = discord.File(io.BytesIO(png_bytes), filename="welcome-vash.png")
                    except Exception as exc:
                        logger.warning("Gagal merender kartu welcome: %s", exc)

                try:
                    if cfg.welcome_use_embed:
                        embed = vash_embed(
                            f"🕯️ Selamat Datang di {guild.name}",
                            text,
                            color_hex=cfg.embed_accent_color if premium else None,
                            is_premium=premium,
                            image_url="attachment://welcome-vash.png" if file_obj else None,
                        )
                        if file_obj:
                            await ch.send(content=member.mention, embed=embed, file=file_obj)
                        else:
                            await ch.send(content=member.mention, embed=embed)
                    else:
                        if file_obj:
                            await ch.send(content=text, file=file_obj)
                        else:
                            await ch.send(content=text)
                except Exception as exc:
                    logger.warning("Gagal mengirim pesan welcome: %s", exc)

        # 4. Welcome DM (Respects Opt-Out & Royal Suite Embed option)
        if cfg.welcome_dm_enabled and not member.bot:
            async with self.bot.db.session() as session:
                opted_out = await is_user_opted_out(session, str(member.id), str(guild.id))
            if not opted_out:
                dm_body = render_template(
                    cfg.welcome_dm_content or DEFAULT_WELCOME_DM_MESSAGE,
                    user=member.display_name,
                    mention=member.mention,
                    server=guild.name,
                    membercount=guild.member_count or len(guild.members),
                    inviter=inviter_name,
                )
                try:
                    await self.bot.send_concierge_dm_to_user(
                        user_id=member.id,
                        guild_id=str(guild.id),
                        guild_name=guild.name,
                        title=cfg.welcome_dm_title or "Surat Penyambutan Resmi",
                        content=dm_body,
                        use_embed=(cfg.welcome_dm_use_embed and premium),
                        is_premium=premium,
                        accent_hex=cfg.embed_accent_color,
                    )
                except Exception:
                    pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        guild = member.guild
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(guild.id), name=guild.name)
            premium = is_guild_premium(cfg)

            if cfg.sticky_roles_enabled and not member.bot:
                keep_ids = [
                    str(r.id)
                    for r in member.roles
                    if r.name != "@everyone" and not r.managed
                ]
                sticky_row = (
                    await session.execute(
                        select(MemberStickyRole).where(
                            MemberStickyRole.guild_id == str(guild.id),
                            MemberStickyRole.user_id == str(member.id),
                        )
                    )
                ).scalar_one_or_none()
                if sticky_row is None:
                    session.add(
                        MemberStickyRole(
                            guild_id=str(guild.id),
                            user_id=str(member.id),
                            role_ids_json=dump_json_list(keep_ids),
                        )
                    )
                else:
                    sticky_row.role_ids_json = dump_json_list(keep_ids)
            await session.commit()

        if cfg.goodbye_enabled and cfg.goodbye_channel_id and cfg.goodbye_channel_id.isdigit():
            ch = guild.get_channel(int(cfg.goodbye_channel_id))
            if isinstance(ch, discord.TextChannel):
                text = render_template(
                    cfg.goodbye_message,
                    user=member.display_name,
                    mention=f"**{member.display_name}**",
                    server=guild.name,
                    membercount=guild.member_count or len(guild.members),
                )
                file_obj: discord.File | None = None
                if cfg.goodbye_use_card:
                    try:
                        png_bytes = await render_welcome_card_async(
                            username=member.display_name,
                            server_name=guild.name,
                            member_count=guild.member_count or len(guild.members),
                            title_template="SELAMAT JALAN",
                            subtitle_template="Jejak langkah Anda dikenang di {server}",
                            font_family=cfg.welcome_font_family,
                            text_color=cfg.welcome_text_color,
                            frame_color=cfg.welcome_frame_color,
                            is_premium=premium,
                            is_goodbye=True,
                            bg_url=cfg.goodbye_bg_url or cfg.welcome_bg_url,
                            avatar_url=str(member.display_avatar.with_size(256).url),
                        )
                        file_obj = discord.File(io.BytesIO(png_bytes), filename="goodbye-vash.png")
                    except Exception:
                        pass

                try:
                    if cfg.goodbye_use_embed:
                        embed = vash_embed(
                            f"🕯️ Tirai Perpisahan — {guild.name}",
                            text,
                            color_hex=cfg.embed_accent_color if premium else None,
                            is_premium=premium,
                            image_url="attachment://goodbye-vash.png" if file_obj else None,
                        )
                        if file_obj:
                            await ch.send(embed=embed, file=file_obj)
                        else:
                            await ch.send(embed=embed)
                    else:
                        if file_obj:
                            await ch.send(content=text, file=file_obj)
                        else:
                            await ch.send(content=text)
                except Exception:
                    pass


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(WelcomeCog(bot))
