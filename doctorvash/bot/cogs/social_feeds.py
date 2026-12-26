from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import defusedxml.ElementTree as ET
import discord
import httpx
from discord import app_commands
from discord.ext import commands, tasks
from sqlalchemy import func, select

from doctorvash.database.models import SocialSubscription
from doctorvash.database.repositories import get_or_create_guild_config
from doctorvash.persona import format_permission_error, vash_embed
from doctorvash.services.tier_guard import (
    MAX_SOCIAL_FEEDS_PREMIUM,
    MAX_SOCIAL_FEEDS_STANDARD,
    TierLimitError,
    check_limit_or_raise,
    is_guild_premium,
)

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot

logger = logging.getLogger("doctorvash.feeds")


class SocialFeedsCog(commands.Cog):
    """Notifikasi Media Sosial: YouTube, Twitch & Reddit."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.poll_feeds_loop.start()

    async def cog_unload(self) -> None:
        self.poll_feeds_loop.cancel()

    feed_group = app_commands.Group(
        name="feed",
        description="Kelola notifikasi otomatis YouTube, Twitch, dan Reddit.",
        guild_only=True,
    )

    @feed_group.command(name="add", description="(Admin) Tambahkan pemantauan kanal YouTube, Twitch, atau Reddit.")
    @app_commands.choices(
        platform=[
            app_commands.Choice(name="YouTube (Channel ID)", value="YOUTUBE"),
            app_commands.Choice(name="Reddit (Subreddit)", value="REDDIT"),
            app_commands.Choice(name="Twitch (Username)", value="TWITCH"),
        ]
    )
    async def feed_add(
        self,
        interaction: discord.Interaction,
        platform: str,
        target: str,
        channel: discord.TextChannel,
        custom_message: str | None = None,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(format_permission_error("Manage Server"), ephemeral=True)
            return

        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            premium = is_guild_premium(cfg)
            count = (
                await session.execute(
                    select(func.count(SocialSubscription.id)).where(
                        SocialSubscription.guild_id == str(interaction.guild.id)
                    )
                )
            ).scalar_one()
            try:
                check_limit_or_raise(
                    premium,
                    count,
                    MAX_SOCIAL_FEEDS_STANDARD,
                    premium_limit=MAX_SOCIAL_FEEDS_PREMIUM,
                    feature_name="Notifikasi Media Sosial",
                )
            except TierLimitError as exc:
                await interaction.response.send_message(exc.message, ephemeral=True)
                return

            sub = SocialSubscription(
                guild_id=str(interaction.guild.id),
                platform=platform.upper(),
                target_handle=target.strip(),
                discord_channel_id=str(channel.id),
                custom_message=custom_message,
            )
            session.add(sub)
            await session.commit()
            await session.refresh(sub)

        await interaction.response.send_message(
            f"🕯️ Pemantauan **{platform.upper()}** (`{target.strip()}`) akan disiarkan ke {channel.mention} (ID: `{sub.id}`).",
            ephemeral=True,
        )

    @feed_group.command(name="list", description="Lihat daftar kanal media sosial yang dipantau.")
    async def feed_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        async with self.bot.db.session() as session:
            rows = (
                await session.execute(
                    select(SocialSubscription).where(
                        SocialSubscription.guild_id == str(interaction.guild.id)
                    )
                )
            ).scalars().all()
        if not rows:
            await interaction.response.send_message("Belum ada kanal sosial yang dipantau.", ephemeral=True)
            return
        lines = [
            f"`#{r.id}` **{r.platform}** — `{r.target_handle}` → <#{r.discord_channel_id}>"
            for r in rows
        ]
        await interaction.response.send_message(
            embed=vash_embed("🕯️ Daftar Notifikasi Sosial", "\n".join(lines)), ephemeral=True
        )

    @feed_group.command(name="remove", description="(Admin) Hentikan pemantauan notifikasi sosial.")
    async def feed_remove(self, interaction: discord.Interaction, feed_id: int) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(format_permission_error("Manage Server"), ephemeral=True)
            return
        async with self.bot.db.session() as session:
            row = (
                await session.execute(
                    select(SocialSubscription).where(
                        SocialSubscription.id == feed_id,
                        SocialSubscription.guild_id == str(interaction.guild.id),
                    )
                )
            ).scalar_one_or_none()
            if row:
                await session.delete(row)
                await session.commit()
        await interaction.response.send_message(
            f"🕯️ Pemantauan notifikasi `#{feed_id}` telah dihentikan.", ephemeral=True
        )

    @tasks.loop(minutes=5)
    async def poll_feeds_loop(self) -> None:
        await self.bot.wait_until_ready()
        async with self.bot.db.session() as session:
            subs = (
                await session.execute(
                    select(SocialSubscription).where(SocialSubscription.enabled.is_(True))
                )
            ).scalars().all()
            if not subs:
                return
            async with httpx.AsyncClient(timeout=10.0) as client:
                for sub in subs:
                    try:
                        await self._check_single_feed(client, sub)
                    except Exception as exc:
                        logger.debug("Feed %s (%s) skip: %s", sub.platform, sub.target_handle, exc)
            await session.commit()

    async def _check_single_feed(self, client: httpx.AsyncClient, sub: SocialSubscription) -> None:
        if not sub.discord_channel_id.isdigit():
            return
        ch = self.bot.get_channel(int(sub.discord_channel_id))
        if not isinstance(ch, discord.TextChannel):
            return

        platform = sub.platform.upper()
        if platform == "YOUTUBE":
            url = f"https://www.youtube.com/feeds/videos.xml?channel_id={sub.target_handle}"
            resp = await client.get(url)
            if resp.status_code != 200:
                return
            root = ET.fromstring(resp.text)
            ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
            entry = root.find("atom:entry", ns)
            if entry is None:
                return
            vid_el = entry.find("yt:videoId", ns)
            title_el = entry.find("atom:title", ns)
            if vid_el is None or not vid_el.text:
                return
            vid = vid_el.text.strip()
            if sub.last_item_id == vid:
                return
            is_first = sub.last_item_id is None
            sub.last_item_id = vid
            if is_first:
                return
            title = title_el.text if title_el is not None else "Video Baru"
            await ch.send(
                embed=vash_embed(
                    f"📺 Tayangan YouTube Baru — {title}",
                    f"{sub.custom_message or 'Sebuah karya terbaru telah diunggah.'}\n\nhttps://www.youtube.com/watch?v={vid}",
                )
            )
        elif platform == "REDDIT":
            sr = sub.target_handle.lstrip("r/").strip()
            resp = await client.get(
                f"https://www.reddit.com/r/{sr}/new.json?limit=1",
                headers={"User-Agent": "doctorvash-bot/1.0"},
            )
            if resp.status_code != 200:
                return
            children = resp.json().get("data", {}).get("children") or []
            if not children:
                return
            post = children[0].get("data", {})
            post_id = post.get("id")
            if not post_id or sub.last_item_id == post_id:
                return
            is_first = sub.last_item_id is None
            sub.last_item_id = post_id
            if is_first:
                return
            await ch.send(
                embed=vash_embed(
                    f"📰 Utas Baru di r/{sr}",
                    f"**{post.get('title', 'Utas Baru')}**\n\nhttps://reddit.com{post.get('permalink', '')}",
                )
            )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(SocialFeedsCog(bot))
