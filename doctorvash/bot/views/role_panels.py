from __future__ import annotations

import re
from typing import TYPE_CHECKING

import discord
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from doctorvash.database.models import RolePanel
from doctorvash.persona import ROLE_GRANT_TEMPLATE, ROLE_REMOVE_TEMPLATE

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot

_STYLE_MAP = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}


async def apply_panel_role_action(
    bot: DoctorVashBot,
    *,
    interaction: discord.Interaction,
    panel_id: int,
    selected_role_ids: list[int],
) -> str:
    """Apply NORMAL, UNIQUE, VERIFY, or DROP role panel modes cleanly."""
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return "Mohon maaf, Tuan/Nyonya. Perintah lencana hanya berlaku di dalam kediaman server."

    async with bot.db.session() as session:
        panel = (
            await session.execute(
                select(RolePanel)
                .options(selectinload(RolePanel.items))
                .where(RolePanel.id == panel_id, RolePanel.guild_id == str(interaction.guild.id))
            )
        ).scalar_one_or_none()

    if panel is None:
        return "Mohon maaf, Tuan/Nyonya. Panel lencana ini tidak lagi terdaftar dalam arsip kediaman."

    member = interaction.user
    mode = (panel.mode or "NORMAL").upper()
    panel_role_objs = [
        interaction.guild.get_role(int(item.role_id))
        for item in panel.items
        if item.role_id.isdigit()
    ]
    panel_role_ids = {r.id for r in panel_role_objs if r is not None}

    responses: list[str] = []
    for role_id in selected_role_ids:
        role = interaction.guild.get_role(role_id)
        if role is None:
            responses.append("Mohon maaf, salah satu lencana tidak ditemukan di server.")
            continue

        has_role = role in member.roles
        try:
            if mode == "VERIFY":
                if has_role:
                    responses.append(f"Tuan/Nyonya telah mengenakan lencana **{role.name}**.")
                else:
                    await member.add_roles(role, reason="doctorvash Panel Verifikasi")
                    responses.append(ROLE_GRANT_TEMPLATE.format(role=role.name))
            elif mode == "DROP":
                if has_role:
                    await member.remove_roles(role, reason="doctorvash Panel Drop")
                    responses.append(ROLE_REMOVE_TEMPLATE.format(role=role.name))
                else:
                    responses.append(f"Tuan/Nyonya saat ini tidak mengenakan lencana **{role.name}**.")
            elif mode == "UNIQUE":
                to_remove = [r for r in member.roles if r.id in panel_role_ids and r.id != role.id]
                if to_remove:
                    await member.remove_roles(*to_remove, reason="doctorvash Panel Unik")
                if has_role:
                    await member.remove_roles(role, reason="doctorvash Panel Unik")
                    responses.append(ROLE_REMOVE_TEMPLATE.format(role=role.name))
                else:
                    await member.add_roles(role, reason="doctorvash Panel Unik")
                    responses.append(ROLE_GRANT_TEMPLATE.format(role=role.name))
            else:  # NORMAL toggle
                if has_role:
                    await member.remove_roles(role, reason="doctorvash Panel Lencana")
                    responses.append(ROLE_REMOVE_TEMPLATE.format(role=role.name))
                else:
                    await member.add_roles(role, reason="doctorvash Panel Lencana")
                    responses.append(ROLE_GRANT_TEMPLATE.format(role=role.name))
        except discord.Forbidden:
            responses.append(
                f"Mohon maaf, Tuan/Nyonya. Kedudukan saya lebih rendah daripada lencana **{role.name}** sehingga tidak dapat memasangkannya."
            )
    return "\n".join(responses) or "Titah telah diproses."


class DynamicRoleButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"vash:rbtn:(?P<panel_id>\d+):(?P<role_id>\d+)",
):
    def __init__(
        self,
        panel_id: int,
        role_id: int,
        *,
        label: str = "Lencana",
        emoji: str | None = None,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    ) -> None:
        super().__init__(
            discord.ui.Button(
                label=label[:80],
                emoji=emoji or None,
                style=style,
                custom_id=f"vash:rbtn:{panel_id}:{role_id}",
            )
        )
        self.panel_id = panel_id
        self.role_id = role_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ) -> DynamicRoleButton:
        return cls(
            int(match.group("panel_id")),
            int(match.group("role_id")),
            label=item.label or "Lencana",
            emoji=str(item.emoji) if item.emoji else None,
            style=item.style,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: DoctorVashBot = interaction.client  # type: ignore[assignment]
        msg = await apply_panel_role_action(
            bot,
            interaction=interaction,
            panel_id=self.panel_id,
            selected_role_ids=[self.role_id],
        )
        await interaction.response.send_message(msg, ephemeral=True)


class DynamicRoleSelect(
    discord.ui.DynamicItem[discord.ui.Select],
    template=r"vash:rsel:(?P<panel_id>\d+)",
):
    def __init__(
        self,
        panel_id: int,
        *,
        options: list[discord.SelectOption] | None = None,
        max_values: int = 1,
    ) -> None:
        super().__init__(
            discord.ui.Select(
                custom_id=f"vash:rsel:{panel_id}",
                placeholder="Pilih lencana kehormatan Anda…",
                min_values=1,
                max_values=max_values,
                options=options or [discord.SelectOption(label="Lencana", value="0")],
            )
        )
        self.panel_id = panel_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Select,
        match: re.Match[str],
    ) -> DynamicRoleSelect:
        return cls(
            int(match.group("panel_id")),
            options=list(item.options),
            max_values=item.max_values or 1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: DoctorVashBot = interaction.client  # type: ignore[assignment]
        selected_ids = [int(v) for v in self.item.values if v.isdigit() and int(v) > 0]
        msg = await apply_panel_role_action(
            bot,
            interaction=interaction,
            panel_id=self.panel_id,
            selected_role_ids=selected_ids,
        )
        await interaction.response.send_message(msg, ephemeral=True)


def build_role_panel_view(panel: RolePanel) -> discord.ui.View | None:
    if panel.ui_type.upper() == "EMOJI":
        return None

    view = discord.ui.View(timeout=None)
    items = list(panel.items)[:25]
    if not items:
        return None

    if panel.ui_type.upper() == "DROPDOWN":
        options = []
        for item in items:
            options.append(
                discord.SelectOption(
                    label=item.label[:100],
                    value=str(item.role_id),
                    description=(item.description[:100] if item.description else None),
                    emoji=item.emoji or None,
                )
            )
        max_vals = 1 if panel.mode.upper() == "UNIQUE" else len(options)
        view.add_item(DynamicRoleSelect(panel.id, options=options, max_values=max_vals))
        return view

    # Default: BUTTON
    for item in items:
        if not item.role_id.isdigit():
            continue
        style = _STYLE_MAP.get((item.button_style or "secondary").lower(), discord.ButtonStyle.secondary)
        view.add_item(
            DynamicRoleButton(
                panel.id,
                int(item.role_id),
                label=item.label,
                emoji=item.emoji,
                style=style,
            )
        )
    return view
