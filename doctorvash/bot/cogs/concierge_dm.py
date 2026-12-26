from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import select

from doctorvash.database.models import DMTemplate
from doctorvash.database.repositories import get_or_create_guild_config
from doctorvash.persona import format_permission_error, vash_embed
from doctorvash.services.dm_concierge import (
    DMOptOutError,
    DMRateLimitError,
    dispatch_concierge_dm,
    set_user_opt_out,
)
from doctorvash.services.tier_guard import TierLimitError
from doctorvash.utils.formatter import render_template

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


class ConciergeDMCog(commands.Cog):
    """Layanan DM Concierge: surat resmi ke profil, opt-out/opt-in, template & audit log."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    dm_group = app_commands.Group(
        name="dm",
        description="Layanan surat pribadi resmi (DM Concierge) ke profil tamu.",
    )

    @dm_group.command(name="send", description="(Admin/Mod) Kirim surat resmi atas nama kediaman ke DM pengguna.")
    @app_commands.guild_only()
    @app_commands.describe(
        target="Tamu penerima surat",
        message="Isi surat resmi yang akan disampaikan",
        title="Judul surat (opsional)",
        use_embed="Gunakan bingkai embed elegan",
    )
    async def dm_send(
        self,
        interaction: discord.Interaction,
        target: discord.Member,
        message: str,
        title: str = "Surat Resmi Concierge",
        use_embed: bool = True,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not (
            interaction.user.guild_permissions.manage_guild
            or interaction.user.guild_permissions.moderate_members
        ):
            await interaction.response.send_message(
                format_permission_error("Manage Server / Moderate Members"),
                ephemeral=True,
            )
            return

        if target.bot:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Pelayan otomatis tidak dapat menerima surat pribadi.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            rendered = render_template(
                message,
                user=target.display_name,
                mention=target.mention,
                server=interaction.guild.name,
                membercount=interaction.guild.member_count or len(interaction.guild.members),
            )
            try:
                log = await dispatch_concierge_dm(
                    session,
                    guild_cfg=cfg,
                    sender_id=str(interaction.user.id),
                    sender_tag=str(interaction.user),
                    recipient_id=str(target.id),
                    recipient_tag=str(target),
                    title=title,
                    content=rendered,
                    use_embed=use_embed,
                    source="DISCORD_CMD",
                    rate_limiter=self.bot.dm_rate_limiter,
                    bot=self.bot,
                    require_premium=True,
                )
            except (TierLimitError, DMOptOutError, DMRateLimitError) as exc:
                await interaction.followup.send(exc.message, ephemeral=True)
                return

        if log.status == "SENT":
            await interaction.followup.send(
                f"✉️ Surat resmi telah diantarkan kepada **{target.display_name}** dan dicatat dalam buku audit.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                f"Mohon maaf, Tuan/Nyonya. Pengantaran surat tertunda (`{log.status}`): {log.error_detail or '-'}",
                ephemeral=True,
            )

    @dm_group.command(name="optout", description="Hentikan penerimaan surat concierge dari kediaman ini (atau global).")
    async def dm_optout(self, interaction: discord.Interaction, global_optout: bool = False) -> None:
        gid = "*" if (global_optout or interaction.guild is None) else str(interaction.guild.id)
        async with self.bot.db.session() as session:
            await set_user_opt_out(session, str(interaction.user.id), gid, opt_out=True)
        scope_text = "seluruh kediaman" if gid == "*" else f"kediaman **{interaction.guild.name}**"
        await interaction.response.send_message(
            f"🗝️ Baiklah, Tuan/Nyonya. Penerimaan surat concierge untuk {scope_text} telah dihentikan.",
            ephemeral=True,
        )

    @dm_group.command(name="optin", description="Buka kembali penerimaan surat concierge dari kediaman ini.")
    async def dm_optin(self, interaction: discord.Interaction, global_optin: bool = False) -> None:
        gid = "*" if (global_optin or interaction.guild is None) else str(interaction.guild.id)
        async with self.bot.db.session() as session:
            await set_user_opt_out(session, str(interaction.user.id), gid, opt_out=False)
        await interaction.response.send_message(
            "✉️ Dengan senang hati, Tuan/Nyonya. Layanan surat concierge kini terbuka kembali untuk Anda.",
            ephemeral=True,
        )

    @dm_group.command(name="template", description="(Admin) Simpan atau lihat template surat DM kediaman.")
    @app_commands.guild_only()
    async def dm_template(
        self,
        interaction: discord.Interaction,
        name: str | None = None,
        title: str | None = None,
        body: str | None = None,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                format_permission_error("Manage Server"), ephemeral=True
            )
            return

        async with self.bot.db.session() as session:
            if name and title and body:
                existing = (
                    await session.execute(
                        select(DMTemplate).where(
                            DMTemplate.guild_id == str(interaction.guild.id),
                            DMTemplate.name == name.lower().strip(),
                        )
                    )
                ).scalar_one_or_none()
                if existing is None:
                    session.add(
                        DMTemplate(
                            guild_id=str(interaction.guild.id),
                            name=name.lower().strip(),
                            title=title,
                            body=body,
                        )
                    )
                else:
                    existing.title = title
                    existing.body = body
                await session.commit()
                await interaction.response.send_message(
                    f"✉️ Template surat `{name.lower().strip()}` telah disimpan rapi.",
                    ephemeral=True,
                )
                return

            templates = (
                await session.execute(
                    select(DMTemplate).where(DMTemplate.guild_id == str(interaction.guild.id))
                )
            ).scalars().all()
        if not templates:
            await interaction.response.send_message(
                "Belum ada template surat DM yang tersimpan di kediaman ini.", ephemeral=True
            )
            return
        lines = [f"• **`{t.name}`** — *{t.title}*" for t in templates]
        await interaction.response.send_message(
            embed=vash_embed("✉️ Arsip Template Surat DM", "\n".join(lines)),
            ephemeral=True,
        )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(ConciergeDMCog(bot))
