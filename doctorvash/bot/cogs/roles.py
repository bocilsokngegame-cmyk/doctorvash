from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from doctorvash.bot.views.role_panels import build_role_panel_view
from doctorvash.database.models import RolePanel, RolePanelItem
from doctorvash.database.repositories import dump_json_list, get_or_create_guild_config, parse_json_list
from doctorvash.persona import (
    ROLE_GRANT_TEMPLATE,
    ROLE_REMOVE_TEMPLATE,
    format_permission_error,
    vash_embed,
)
from doctorvash.services.tier_guard import (
    TierLimitError,
    is_guild_premium,
    validate_panel_creation_for_tier,
)

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


class RolesCog(commands.Cog):
    """Manajemen Lencana: Reaction/Button/Dropdown Roles, Auto-Role, Sticky & Self-Assignable."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    rolepanel_group = app_commands.Group(
        name="rolepanel",
        description="Kelola panel pemilihan lencana (Reaction, Button, Dropdown).",
        guild_only=True,
    )
    role_group = app_commands.Group(
        name="role",
        description="Ambil, lepas, atau atur lencana kediaman.",
        guild_only=True,
    )

    @rolepanel_group.command(name="create", description="Buat panel lencana baru dan kirim ke saluran ini.")
    @app_commands.describe(
        title="Judul panel lencana",
        role="Role pertama yang ditambahkan ke panel",
        ui_type="Jenis antarmuka panel",
        mode="Mode panel lencana",
        emoji="Emoji opsional untuk lencana pertama",
        description="Keterangan panel",
    )
    @app_commands.choices(
        ui_type=[
            app_commands.Choice(name="Tombol (Button)", value="BUTTON"),
            app_commands.Choice(name="Menu Pilihan (Dropdown)", value="DROPDOWN"),
            app_commands.Choice(name="Reaksi Emoji (Reaction)", value="EMOJI"),
        ],
        mode=[
            app_commands.Choice(name="Normal (Bebas Pilih)", value="NORMAL"),
            app_commands.Choice(name="Unik (Hanya Satu — Royal Suite)", value="UNIQUE"),
            app_commands.Choice(name="Verifikasi (Ambil Saja)", value="VERIFY"),
            app_commands.Choice(name="Drop (Lepas Saja — Royal Suite)", value="DROP"),
        ],
    )
    async def rolepanel_create(
        self,
        interaction: discord.Interaction,
        title: str,
        role: discord.Role,
        ui_type: str = "BUTTON",
        mode: str = "NORMAL",
        emoji: str | None = None,
        description: str = "Pilih lencana kehormatan yang hendak Anda sematkan di kerah jubah Anda.",
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(
                format_permission_error("Manage Roles"), ephemeral=True
            )
            return

        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            premium = is_guild_premium(cfg)
            existing_count = (
                await session.execute(
                    select(func.count(RolePanel.id)).where(RolePanel.guild_id == str(interaction.guild.id))
                )
            ).scalar_one()
            try:
                validate_panel_creation_for_tier(
                    premium,
                    existing_panel_count=existing_count,
                    item_count=1,
                    mode=mode,
                )
            except TierLimitError as exc:
                await interaction.response.send_message(exc.message, ephemeral=True)
                return

            panel = RolePanel(
                guild_id=str(interaction.guild.id),
                channel_id=str(interaction.channel_id),
                title=title,
                description=description,
                ui_type=ui_type.upper(),
                mode=mode.upper(),
            )
            panel.items.append(
                RolePanelItem(
                    role_id=str(role.id),
                    role_name=role.name,
                    label=role.name[:80],
                    emoji=emoji or ("⚜️" if ui_type.upper() == "EMOJI" else None),
                    button_style="secondary",
                )
            )
            session.add(panel)
            await session.commit()
            await session.refresh(panel, attribute_names=["items"])

            if isinstance(interaction.channel, discord.TextChannel):
                emb = vash_embed(
                    f"🎩 {panel.title}",
                    f"{panel.description}\n\n*Mode Lencana: `{panel.mode}`*",
                    color_hex=cfg.embed_accent_color if premium else None,
                    is_premium=premium,
                )
                view = build_role_panel_view(panel)
                sent_msg = await interaction.channel.send(embed=emb, view=view)
                panel.message_id = str(sent_msg.id)
                if panel.ui_type == "EMOJI":
                    for item in panel.items:
                        if item.emoji:
                            try:
                                await sent_msg.add_reaction(item.emoji)
                            except Exception:
                                pass
                await session.commit()

        await interaction.response.send_message(
            f"🎩 Titah dilaksanakan, Tuan/Nyonya. Panel **{panel.title}** (ID: `{panel.id}`) telah diterbitkan.",
            ephemeral=True,
        )

    @rolepanel_group.command(name="publish", description="Terbitkan ulang panel lencana dari Dashboard ke saluran ini.")
    async def rolepanel_publish(self, interaction: discord.Interaction, panel_id: int) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(
                format_permission_error("Manage Roles"), ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            premium = is_guild_premium(cfg)
            panel = (
                await session.execute(
                    select(RolePanel)
                    .options(selectinload(RolePanel.items))
                    .where(RolePanel.id == panel_id, RolePanel.guild_id == str(interaction.guild.id))
                )
            ).scalar_one_or_none()
            if panel is None:
                await interaction.response.send_message(
                    "Mohon maaf, Tuan/Nyonya. Panel lencana tersebut tidak ditemukan.", ephemeral=True
                )
                return
            if not isinstance(interaction.channel, discord.TextChannel):
                return
            emb = vash_embed(
                f"🎩 {panel.title}",
                f"{panel.description}\n\n*Mode Lencana: `{panel.mode}`*",
                color_hex=cfg.embed_accent_color if premium else None,
                is_premium=premium,
            )
            view = build_role_panel_view(panel)
            sent = await interaction.channel.send(embed=emb, view=view)
            panel.channel_id = str(interaction.channel.id)
            panel.message_id = str(sent.id)
            if panel.ui_type.upper() == "EMOJI":
                for item in panel.items:
                    if item.emoji:
                        try:
                            await sent.add_reaction(item.emoji)
                        except Exception:
                            pass
            await session.commit()
        await interaction.response.send_message(
            f"⚜️ Panel lencana `{panel_id}` berhasil dipajang di serambi ini.", ephemeral=True
        )

    @rolepanel_group.command(name="list", description="Lihat daftar seluruh panel lencana di kediaman ini.")
    async def rolepanel_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        async with self.bot.db.session() as session:
            panels = (
                await session.execute(
                    select(RolePanel)
                    .options(selectinload(RolePanel.items))
                    .where(RolePanel.guild_id == str(interaction.guild.id))
                )
            ).scalars().all()
        if not panels:
            await interaction.response.send_message(
                "Belum ada lencana yang disiapkan di kediaman ini.", ephemeral=True
            )
            return
        lines = [
            f"`#{p.id}` **{p.title}** — `{p.ui_type}` / `{p.mode}` ({len(p.items)} lencana)"
            for p in panels
        ]
        await interaction.response.send_message(
            embed=vash_embed("🎩 Daftar Panel Lencana", "\n".join(lines)), ephemeral=True
        )

    @rolepanel_group.command(name="delete", description="Hapus panel lencana berdasarkan ID.")
    async def rolepanel_delete(self, interaction: discord.Interaction, panel_id: int) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(
                format_permission_error("Manage Roles"), ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            panel = (
                await session.execute(
                    select(RolePanel).where(
                        RolePanel.id == panel_id, RolePanel.guild_id == str(interaction.guild.id)
                    )
                )
            ).scalar_one_or_none()
            if panel is None:
                await interaction.response.send_message("Panel tidak ditemukan.", ephemeral=True)
                return
            await session.delete(panel)
            await session.commit()
        await interaction.response.send_message(
            f"🕯️ Panel lencana `#{panel_id}` telah diarsipkan dan dihapus.", ephemeral=True
        )

    @role_group.command(name="selfadd", description="(Admin) Daftarkan role ke daftar Self-Assignable Roles.")
    async def role_selfadd(self, interaction: discord.Interaction, role: discord.Role) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_roles:
            await interaction.response.send_message(
                format_permission_error("Manage Roles"), ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            ids = parse_json_list(cfg.self_assignable_role_ids)
            if str(role.id) not in ids:
                ids.append(str(role.id))
            cfg.self_assignable_role_ids = dump_json_list(ids)
            await session.commit()
        await interaction.response.send_message(
            f"🎩 Lencana **{role.name}** kini tersedia dalam daftar lencana mandiri (`/role claim`).",
            ephemeral=True,
        )

    @role_group.command(name="list", description="Lihat daftar lencana yang dapat diambil secara mandiri.")
    async def role_list(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        cfg = await self.bot.get_guild_config(interaction.guild.id, name=interaction.guild.name)
        ids = parse_json_list(cfg.self_assignable_role_ids)
        roles = [interaction.guild.get_role(int(rid)) for rid in ids if rid.isdigit()]
        names = [f"• {r.mention}" for r in roles if r is not None]
        body = "\n".join(names) if names else "Belum ada lencana mandiri yang terdaftar."
        await interaction.response.send_message(
            embed=vash_embed("🎩 Lencana Mandiri Kediaman", body), ephemeral=True
        )

    @role_group.command(name="claim", description="Sematkan lencana mandiri ke profil Anda.")
    async def role_claim(self, interaction: discord.Interaction, role: discord.Role) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        cfg = await self.bot.get_guild_config(interaction.guild.id, name=interaction.guild.name)
        allowed = set(parse_json_list(cfg.self_assignable_role_ids))
        if str(role.id) not in allowed:
            await interaction.response.send_message(
                f"Mohon maaf, Tuan/Nyonya. Lencana **{role.name}** belum termasuk daftar lencana mandiri.",
                ephemeral=True,
            )
            return
        try:
            await interaction.user.add_roles(role, reason="Self-Assignable Role doctorvash")
            await interaction.response.send_message(
                ROLE_GRANT_TEMPLATE.format(role=role.name), ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                format_permission_error("Manage Roles (posisi hierarki lebih tinggi)"),
                ephemeral=True,
            )

    @role_group.command(name="remove", description="Lepaskan lencana mandiri dari profil Anda.")
    async def role_remove(self, interaction: discord.Interaction, role: discord.Role) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        cfg = await self.bot.get_guild_config(interaction.guild.id, name=interaction.guild.name)
        allowed = set(parse_json_list(cfg.self_assignable_role_ids))
        if str(role.id) not in allowed:
            await interaction.response.send_message(
                f"Mohon maaf, Tuan/Nyonya. Lencana **{role.name}** hanya dapat dilepas oleh pengurus.",
                ephemeral=True,
            )
            return
        try:
            await interaction.user.remove_roles(role, reason="Self-Assignable Role Remove doctorvash")
            await interaction.response.send_message(
                ROLE_REMOVE_TEMPLATE.format(role=role.name), ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                format_permission_error("Manage Roles"), ephemeral=True
            )

    @role_group.command(name="autorole", description="(Admin) Atur Auto-Role untuk Tamu atau Pelayan Otomatis.")
    @app_commands.choices(
        target=[
            app_commands.Choice(name="Tamu (Manusia)", value="human"),
            app_commands.Choice(name="Pelayan Otomatis (Bot)", value="bot"),
        ]
    )
    async def role_autorole(
        self,
        interaction: discord.Interaction,
        enabled: bool,
        role: discord.Role | None = None,
        target: str = "human",
        delay_seconds: app_commands.Range[int, 0, 300] = 0,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                format_permission_error("Manage Server"), ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            cfg.auto_role_enabled = enabled
            cfg.auto_role_delay_sec = delay_seconds
            if role is not None:
                if target == "bot":
                    ids = parse_json_list(cfg.auto_role_bot_ids)
                    if str(role.id) not in ids:
                        ids.append(str(role.id))
                    cfg.auto_role_bot_ids = dump_json_list(ids)
                else:
                    ids = parse_json_list(cfg.auto_role_human_ids)
                    if str(role.id) not in ids:
                        ids.append(str(role.id))
                    cfg.auto_role_human_ids = dump_json_list(ids)
            await session.commit()
        await interaction.response.send_message(
            f"🎩 Pengaturan **Auto-Role** ({'Aktif' if enabled else 'Nonaktif'}, jeda {delay_seconds}d) telah diperbarui.",
            ephemeral=True,
        )

    @role_group.command(name="sticky", description="(Admin) Aktif/nonaktifkan Role Persistence (Sticky Roles).")
    async def role_sticky(self, interaction: discord.Interaction, enabled: bool) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(
                format_permission_error("Manage Server"), ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            cfg.sticky_roles_enabled = enabled
            await session.commit()
        await interaction.response.send_message(
            f"🎩 **Role Persistence (Sticky Roles)** kini {'diaktifkan' if enabled else 'dinonaktifkan'}.",
            ephemeral=True,
        )

    async def _handle_reaction_panel(
        self, payload: discord.RawReactionActionEvent, *, added: bool
    ) -> None:
        if not payload.guild_id or (self.bot.user and payload.user_id == self.bot.user.id):
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        member = guild.get_member(payload.user_id)
        if member is None or member.bot:
            return

        async with self.bot.db.session() as session:
            panel = (
                await session.execute(
                    select(RolePanel)
                    .options(selectinload(RolePanel.items))
                    .where(
                        RolePanel.guild_id == str(guild.id),
                        RolePanel.message_id == str(payload.message_id),
                        RolePanel.ui_type == "EMOJI",
                    )
                )
            ).scalar_one_or_none()
        if panel is None:
            return

        emoji_str = str(payload.emoji)
        matched = next(
            (item for item in panel.items if item.emoji and item.emoji.strip() == emoji_str),
            None,
        )
        if matched is None or not matched.role_id.isdigit():
            return
        role = guild.get_role(int(matched.role_id))
        if role is None:
            return

        mode = panel.mode.upper()
        try:
            if added:
                if mode == "DROP":
                    await member.remove_roles(role, reason="Reaction Role DROP")
                else:
                    if mode == "UNIQUE":
                        panel_rids = {int(i.role_id) for i in panel.items if i.role_id.isdigit()}
                        to_strip = [r for r in member.roles if r.id in panel_rids and r.id != role.id]
                        if to_strip:
                            await member.remove_roles(*to_strip, reason="Reaction Role UNIQUE")
                    await member.add_roles(role, reason="Reaction Role")
            else:
                if mode in {"NORMAL", "UNIQUE"}:
                    await member.remove_roles(role, reason="Reaction Role Removed")
        except discord.Forbidden:
            pass

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction_panel(payload, added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction_panel(payload, added=False)


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(RolesCog(bot))
