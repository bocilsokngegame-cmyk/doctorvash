from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks
from sqlalchemy import func, select

from doctorvash.bot.views.interactive import EmbedBuilderModal, PollView
from doctorvash.database.models import CustomCommand, Reminder, SocialProfile, StarboardEntry
from doctorvash.database.repositories import get_or_create_guild_config
from doctorvash.persona import format_permission_error, vash_embed
from doctorvash.services.redeem_service import generate_redeem_code
from doctorvash.services.tier_guard import (
    MAX_CUSTOM_COMMANDS_STANDARD,
    TierLimitError,
    check_limit_or_raise,
    is_guild_premium,
)
from doctorvash.utils.formatter import render_template

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot

_DURATION_RE = re.compile(r"^(\d+)([smhd])$", re.I)


def _parse_duration(raw: str) -> timedelta | None:
    m = _DURATION_RE.match(raw.strip())
    if not m:
        return None
    val = int(m.group(1))
    unit = m.group(2).lower()
    if unit == "s":
        return timedelta(seconds=val)
    if unit == "m":
        return timedelta(minutes=val)
    if unit == "h":
        return timedelta(hours=val)
    if unit == "d":
        return timedelta(days=val)
    return None


class UtilityCog(commands.Cog):
    """Utilitas: Info, Avatar, Poll, Remind, AFK, Embed Builder, Starboard, Custom Commands, Premium & AI Concierge."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.reminder_loop.start()

    async def cog_unload(self) -> None:
        self.reminder_loop.cancel()

    customcmd_group = app_commands.Group(
        name="customcmd",
        description="Kelola perintah kustom (!trigger) milik kediaman.",
        guild_only=True,
    )

    @tasks.loop(seconds=20)
    async def reminder_loop(self) -> None:
        await self.bot.wait_until_ready()
        now = datetime.now(UTC)
        async with self.bot.db.session() as session:
            due = (
                await session.execute(
                    select(Reminder).where(Reminder.delivered.is_(False), Reminder.remind_at <= now)
                )
            ).scalars().all()
            if not due:
                return
            for rem in due:
                rem.delivered = True
                if rem.channel_id.isdigit():
                    ch = self.bot.get_channel(int(rem.channel_id))
                    if isinstance(ch, discord.TextChannel):
                        try:
                            await ch.send(
                                content=f"<@{rem.user_id}>",
                                embed=vash_embed(
                                    "🕯️ Pengingat Tiba Tepat Waktu",
                                    f"Mohon maaf mengganggu ketenangan Anda, Tuan/Nyonya <@{rem.user_id}>. "
                                    f"Anda menitipkan pesan ini kepada saya:\n> **{rem.message}**",
                                ),
                            )
                        except Exception:
                            pass
            await session.commit()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        # 1. Clear AFK if author returned & notify mentions if target is AFK
        async with self.bot.db.session() as session:
            author_prof = (
                await session.execute(
                    select(SocialProfile).where(SocialProfile.user_id == str(message.author.id))
                )
            ).scalar_one_or_none()
            if author_prof and author_prof.afk_reason:
                author_prof.afk_reason = None
                author_prof.afk_since = None
                await session.commit()
                try:
                    await message.channel.send(
                        f"🕯️ Selamat datang kembali, Tuan/Nyonya {message.author.mention}. Status *AFK* Anda telah saya cabut.",
                        delete_after=6,
                    )
                except Exception:
                    pass

            if message.mentions:
                mentioned_ids = [str(u.id) for u in message.mentions if not u.bot]
                if mentioned_ids:
                    afk_rows = (
                        await session.execute(
                            select(SocialProfile).where(
                                SocialProfile.user_id.in_(mentioned_ids),
                                SocialProfile.afk_reason.is_not(None),
                            )
                        )
                    ).scalars().all()
                    for row in afk_rows:
                        try:
                            await message.channel.send(
                                f"🕯️ Mohon maaf, Tuan/Nyonya. <@{row.user_id}> sedang beristirahat (*AFK*): **{row.afk_reason}**",
                                delete_after=8,
                            )
                        except Exception:
                            pass

            # 2. Custom command prefix trigger (!trigger)
            if message.guild is not None:
                cfg = await get_or_create_guild_config(session, str(message.guild.id), name=message.guild.name)
                prefix = cfg.prefix or "!"
                if message.content.startswith(prefix):
                    cmd_word = message.content[len(prefix) :].strip().split(" ", 1)[0].lower()
                    if cmd_word:
                        cc = (
                            await session.execute(
                                select(CustomCommand).where(
                                    CustomCommand.guild_id == str(message.guild.id),
                                    CustomCommand.trigger == cmd_word,
                                )
                            )
                        ).scalar_one_or_none()
                        if cc is not None:
                            rendered = render_template(
                                cc.response,
                                user=message.author.display_name,
                                mention=message.author.mention,
                                server=message.guild.name,
                                membercount=message.guild.member_count or len(message.guild.members),
                            )
                            if cc.use_embed:
                                await message.channel.send(embed=vash_embed(f"🕯️ {cmd_word}", rendered))
                            else:
                                await message.channel.send(rendered)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        if not payload.guild_id or str(payload.emoji) != "⭐":
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        cfg = await self.bot.get_guild_config(guild.id, name=guild.name)
        if not cfg.starboard_enabled or not cfg.starboard_channel_id or not cfg.starboard_channel_id.isdigit():
            return
        star_ch = guild.get_channel(int(cfg.starboard_channel_id))
        if not isinstance(star_ch, discord.TextChannel) or payload.channel_id == star_ch.id:
            return
        src_ch = guild.get_channel(payload.channel_id)
        if not isinstance(src_ch, discord.TextChannel):
            return
        try:
            src_msg = await src_ch.fetch_message(payload.message_id)
        except Exception:
            return
        star_react = next((r for r in src_msg.reactions if str(r.emoji) == "⭐"), None)
        count = star_react.count if star_react else 0
        if count < max(1, int(cfg.starboard_threshold or 3)):
            return

        emb = vash_embed(
            f"⭐ Sorotan Aula — {count} Bintang",
            f"{src_msg.content or '*[Lampiran Visual]*'}\n\n[Menuju Risalah Asli]({src_msg.jump_url})",
            thumbnail_url=str(src_msg.author.display_avatar.url),
            footer=f"Oleh {src_msg.author.display_name} di #{src_ch.name}",
        )
        if src_msg.attachments:
            emb.set_image(url=src_msg.attachments[0].url)

        async with self.bot.db.session() as session:
            entry = (
                await session.execute(
                    select(StarboardEntry).where(
                        StarboardEntry.guild_id == str(guild.id),
                        StarboardEntry.source_message_id == str(src_msg.id),
                    )
                )
            ).scalar_one_or_none()
            if entry and entry.starboard_message_id and entry.starboard_message_id.isdigit():
                try:
                    existing_msg = await star_ch.fetch_message(int(entry.starboard_message_id))
                    await existing_msg.edit(embed=emb)
                    entry.star_count = count
                    await session.commit()
                    return
                except Exception:
                    pass
            posted = await star_ch.send(embed=emb)
            if entry is None:
                session.add(
                    StarboardEntry(
                        guild_id=str(guild.id),
                        source_message_id=str(src_msg.id),
                        starboard_message_id=str(posted.id),
                        channel_id=str(src_ch.id),
                        author_id=str(src_msg.author.id),
                        star_count=count,
                    )
                )
            else:
                entry.starboard_message_id = str(posted.id)
                entry.star_count = count
            await session.commit()

    @app_commands.command(name="serverinfo", description="Lihat catatan lengkap tentang kediaman server ini.")
    @app_commands.guild_only()
    async def serverinfo(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        g = interaction.guild
        cfg = await self.bot.get_guild_config(g.id, name=g.name)
        tier = "⚜️ Royal Suite (Premium)" if is_guild_premium(cfg) else "Standard"
        desc = (
            f"**Pemilik Kediaman:** <@{g.owner_id}>\n"
            f"**Total Tamu:** `{g.member_count or len(g.members)}`\n"
            f"**Jumlah Saluran:** `{len(g.channels)}`\n"
            f"**Jumlah Lencana:** `{len(g.roles)}`\n"
            f"**Status Layanan:** {tier}"
        )
        await interaction.response.send_message(
            embed=vash_embed(
                f"🏛️ Profil Kediaman — {g.name}",
                desc,
                is_premium=is_guild_premium(cfg),
                thumbnail_url=str(g.icon.url) if g.icon else None,
            )
        )

    @app_commands.command(name="userinfo", description="Lihat informasi lengkap akun seorang tamu.")
    @app_commands.guild_only()
    async def userinfo(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        target = member or (interaction.user if isinstance(interaction.user, discord.Member) else None)
        if target is None:
            return
        roles = [r.mention for r in target.roles if r.name != "@everyone"][:10]
        desc = (
            f"**ID:** `{target.id}`\n"
            f"**Akun Dibuat:** <t:{int(target.created_at.timestamp())}:D>\n"
            f"**Tiba di Kediaman:** {f'<t:{int(target.joined_at.timestamp())}:D>' if target.joined_at else '-'}\n"
            f"**Lencana:** {', '.join(roles) if roles else 'Belum ada'}"
        )
        await interaction.response.send_message(
            embed=vash_embed(
                f"🎩 Catatan Tamu — {target.display_name}",
                desc,
                thumbnail_url=str(target.display_avatar.url),
            )
        )

    @app_commands.command(name="avatar", description="Tampilkan potret avatar resolusi tinggi milik tamu.")
    async def avatar(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        target = member or interaction.user
        await interaction.response.send_message(
            embed=vash_embed(
                f"🕯️ Potret {target.display_name}",
                f"[Unduh Resolusi Penuh]({target.display_avatar.with_size(1024).url})",
                image_url=str(target.display_avatar.with_size(1024).url),
            )
        )

    @app_commands.command(name="poll", description="Buat pemungutan suara interaktif di ruang jamuan.")
    @app_commands.guild_only()
    async def poll(
        self,
        interaction: discord.Interaction,
        question: str,
        option1: str,
        option2: str,
        option3: str | None = None,
        option4: str | None = None,
    ) -> None:
        opts = [o for o in (option1, option2, option3, option4) if o]
        view = PollView(question, opts)
        await interaction.response.send_message(embed=view.render_embed(), view=view)

    @app_commands.command(name="remind", description="Titipkan pengingat kepada Doctor Vash (misal: 10m, 2h, 1d).")
    async def remind(self, interaction: discord.Interaction, duration: str, message: str) -> None:
        delta = _parse_duration(duration)
        if delta is None or delta.total_seconds() < 5:
            await interaction.response.send_message(
                "Mohon gunakan format durasi yang sah seperti `30s`, `10m`, `2h`, atau `1d`.", ephemeral=True
            )
            return
        remind_at = datetime.now(UTC) + delta
        async with self.bot.db.session() as session:
            session.add(
                Reminder(
                    user_id=str(interaction.user.id),
                    guild_id=str(interaction.guild.id) if interaction.guild else None,
                    channel_id=str(interaction.channel_id),
                    message=message[:500],
                    remind_at=remind_at,
                )
            )
            await session.commit()
        await interaction.response.send_message(
            f"🕯️ Dicatat, Tuan/Nyonya. Saya akan mengetuk pintu Anda pada <t:{int(remind_at.timestamp())}:R>."
        )

    @app_commands.command(name="afk", description="Tetapkan status beristirahat (AFK) beserta alasannya.")
    async def afk(
        self, interaction: discord.Interaction, reason: str = "Sedang beristirahat di beranda."
    ) -> None:
        async with self.bot.db.session() as session:
            prof = (
                await session.execute(
                    select(SocialProfile).where(SocialProfile.user_id == str(interaction.user.id))
                )
            ).scalar_one_or_none()
            if prof is None:
                prof = SocialProfile(user_id=str(interaction.user.id))
                session.add(prof)
            prof.afk_reason = reason[:200]
            prof.afk_since = datetime.now(UTC)
            await session.commit()
        await interaction.response.send_message(
            f"🕯️ Baiklah, Tuan/Nyonya. Saya telah mencatat status *AFK* Anda: **{reason}**."
        )

    @app_commands.command(name="embed", description="(Admin) Buka perancang risalah embed interaktif.")
    @app_commands.guild_only()
    async def embed_cmd(
        self, interaction: discord.Interaction, channel: discord.TextChannel | None = None
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_messages:
            await interaction.response.send_message(
                format_permission_error("Manage Messages"), ephemeral=True
            )
            return
        target = channel or (
            interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None
        )
        if target is None:
            return
        cfg = await self.bot.get_guild_config(interaction.guild.id, name=interaction.guild.name)
        await interaction.response.send_modal(
            EmbedBuilderModal(target, is_guild_premium(cfg))
        )

    @customcmd_group.command(name="add", description="(Admin) Tambahkan perintah kustom !trigger.")
    async def customcmd_add(
        self,
        interaction: discord.Interaction,
        trigger: str,
        response: str,
        use_embed: bool = False,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(format_permission_error("Manage Server"), ephemeral=True)
            return
        clean_trigger = trigger.lstrip("!").strip().lower()
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            premium = is_guild_premium(cfg)
            existing = (
                await session.execute(
                    select(CustomCommand).where(
                        CustomCommand.guild_id == str(interaction.guild.id),
                        CustomCommand.trigger == clean_trigger,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                count = (
                    await session.execute(
                        select(func.count(CustomCommand.id)).where(
                            CustomCommand.guild_id == str(interaction.guild.id)
                        )
                    )
                ).scalar_one()
                try:
                    check_limit_or_raise(
                        premium,
                        count,
                        MAX_CUSTOM_COMMANDS_STANDARD,
                        feature_name="Custom Commands",
                    )
                except TierLimitError as exc:
                    await interaction.response.send_message(exc.message, ephemeral=True)
                    return
                session.add(
                    CustomCommand(
                        guild_id=str(interaction.guild.id),
                        trigger=clean_trigger,
                        response=response,
                        use_embed=use_embed,
                        created_by=str(interaction.user.id),
                    )
                )
            else:
                existing.response = response
                existing.use_embed = use_embed
            await session.commit()
        await interaction.response.send_message(
            f"🎩 Perintah kustom `{cfg.prefix}{clean_trigger}` telah disimpan rapi.", ephemeral=True
        )

    @customcmd_group.command(name="remove", description="(Admin) Hapus perintah kustom.")
    async def customcmd_remove(self, interaction: discord.Interaction, trigger: str) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(format_permission_error("Manage Server"), ephemeral=True)
            return
        clean = trigger.lstrip("!").strip().lower()
        async with self.bot.db.session() as session:
            row = (
                await session.execute(
                    select(CustomCommand).where(
                        CustomCommand.guild_id == str(interaction.guild.id),
                        CustomCommand.trigger == clean,
                    )
                )
            ).scalar_one_or_none()
            if row:
                await session.delete(row)
                await session.commit()
        await interaction.response.send_message(
            f"🕯️ Perintah kustom `{clean}` telah dihapus dari arsip.", ephemeral=True
        )

    @customcmd_group.command(name="list", description="Lihat daftar perintah kustom di kediaman ini.")
    async def customcmd_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            rows = (
                await session.execute(
                    select(CustomCommand).where(CustomCommand.guild_id == str(interaction.guild.id))
                )
            ).scalars().all()
        if not rows:
            await interaction.response.send_message("Belum ada perintah kustom yang terdaftar.", ephemeral=True)
            return
        lines = [f"• `{cfg.prefix}{r.trigger}`" for r in rows]
        await interaction.response.send_message(
            embed=vash_embed("🎩 Daftar Perintah Kustom", "\n".join(lines)), ephemeral=True
        )

    @app_commands.command(name="premium", description="Informasi layanan Royal Suite & cara penukaran Kunci Emas.")
    async def premium(self, interaction: discord.Interaction) -> None:
        base_url = self.bot.settings.public_web_url.rstrip("/")
        guild_status = "Standard"
        is_prem = False
        if interaction.guild:
            cfg = await self.bot.get_guild_config(interaction.guild.id, name=interaction.guild.name)
            is_prem = is_guild_premium(cfg)
            if is_prem:
                exp = (
                    f"hingga <t:{int(cfg.premium_expires_at.timestamp())}:D>"
                    if cfg.premium_expires_at
                    else "Lifetime (Abadi)"
                )
                guild_status = f"⚜️ **Royal Suite Aktif** ({exp})"

        desc = (
            f"**Status Kediaman:** {guild_status}\n\n"
            "Keistimewaan **Royal Suite** membuka seluruh pilihan huruf kartu (*Serif*, *Kaligrafi*, *Modern*), "
            "aksen warna pesan & bingkai, panel lencana tanpa batas, mode *Unik/Drop*, layanan *Custom DM Concierge*, "
            "filter Regex, proteksi *Anti-Raid*, serta hingga 25 kanal notifikasi sosial.\n\n"
            f"**Langkah Aktivasi:**\n"
            f"1. Hubungi Pemilik melalui [Support Server]({self.bot.settings.support_server_url}) / DM Owner untuk memperoleh **Kode Redeem** (`VASH-XXXX-XXXX-XXXX`).\n"
            f"2. Tukarkan kode secara instan melalui Portal Web: {base_url}/redeem"
        )
        await interaction.response.send_message(
            embed=vash_embed("⚜️ Royal Suite — Kunci Keistimewaan", desc, is_premium=is_prem)
        )

    @app_commands.command(name="ask", description="Berbincang atau meminta panduan dari Doctor Vash.")
    async def ask(self, interaction: discord.Interaction, pertanyaan: str) -> None:
        await interaction.response.defer()
        answer = await self.bot.ai_service.reply(
            pertanyaan, user_display=interaction.user.display_name
        )
        await interaction.followup.send(
            embed=vash_embed("🎩 Sabda Kepala Pelayan Vash", answer)
        )

    @app_commands.command(name="help", description="Panduan buku layanan lengkap Doctor Vash.")
    async def help_cmd(self, interaction: discord.Interaction) -> None:
        desc = (
            "Salam hormat, Tuan/Nyonya. Berikut indeks layanan utama saya:\n\n"
            "**⚜️ Sambutan & Lencana:** `/rolepanel`, `/role` *(+ Dashboard Editor Sambutan & Kartu)*\n"
            "**✉️ Surat Concierge:** `/dm send`, `/dm optout`, `/dm optin`, `/dm template`\n"
            "**🕯️ Tata Tertib:** `/ban`, `/unban`, `/softban`, `/kick`, `/timeout`, `/unmute`, `/warn`, `/warnings`, `/clear`, `/slowmode`, `/lock`, `/unlock`\n"
            "**🎩 Derajat & Ekonomi:** `/rank`, `/leaderboard`, `/rolereward`, `/balance`, `/daily`, `/give`, `/shop`, `/inventory`\n"
            "**🎭 Sosial & Hiburan:** `/profile`, `/setbio`, `/rep`, `/marry`, `/divorce`, `/hug`..`/kiss`, `/8ball`, `/slots`, `/ship`, `/meme`, `/quote`\n"
            "**🗝️ Utilitas & Royal Suite:** `/serverinfo`, `/userinfo`, `/avatar`, `/poll`, `/remind`, `/afk`, `/embed`, `/customcmd`, `/feed`, `/premium`, `/ask`"
        )
        await interaction.response.send_message(embed=vash_embed("🕯️ Buku Layanan Doctor Vash", desc))

    @app_commands.command(name="genkey", description="(Khusus Owner Bot) Terbitkan Kunci Emas Royal Suite sekali pakai.")
    @app_commands.choices(
        duration_days=[
            app_commands.Choice(name="1 Bulan (30 Hari)", value=30),
            app_commands.Choice(name="3 Bulan (90 Hari)", value=90),
            app_commands.Choice(name="1 Tahun (365 Hari)", value=365),
            app_commands.Choice(name="Lifetime (Abadi)", value=0),
        ]
    )
    async def genkey(
        self,
        interaction: discord.Interaction,
        duration_days: app_commands.Choice[int],
        note: str | None = None,
    ) -> None:
        owner_id = self.bot.settings.owner_discord_id
        if not owner_id or str(interaction.user.id) != owner_id:
            await interaction.response.send_message(
                format_permission_error("Pemilik Utama Doctor Vash (OWNER_DISCORD_ID)"),
                ephemeral=True,
            )
            return
        async with self.bot.db.session() as session:
            plaintext, record = await generate_redeem_code(
                session,
                created_by_user_id=str(interaction.user.id),
                duration_days=duration_days.value,
                note=note,
            )
        await interaction.response.send_message(
            embed=vash_embed(
                "🗝️ Kunci Emas Diterbitkan",
                f"**Kode Redeem:** `{plaintext}`\n"
                f"**Paket:** {record.package_label}\n"
                f"**Catatan:** {record.note or '-'}\n\n"
                "*Kode ini bersifat sekali pakai dan tersimpan terenkripsi (SHA-256) di arsip.*",
                is_premium=True,
            ),
            ephemeral=True,
        )

    @app_commands.command(name="revokekey", description="(Khusus Owner Bot) Cabut status Royal Suite sebuah server.")
    async def revokekey(self, interaction: discord.Interaction, guild_id: str) -> None:
        owner_id = self.bot.settings.owner_discord_id
        if not owner_id or str(interaction.user.id) != owner_id:
            await interaction.response.send_message(
                format_permission_error("Pemilik Utama Doctor Vash"), ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, guild_id)
            cfg.is_premium = False
            cfg.premium_tier = "STANDARD"
            cfg.premium_expires_at = None
            cfg.xp_multiplier = 1.0
            await session.commit()
        await self.bot.cache_bus.invalidate_guild(guild_id)
        await interaction.response.send_message(
            f"🗝️ Status Royal Suite untuk kediaman `{guild_id}` telah dicabut.", ephemeral=True
        )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(UtilityCog(bot))
