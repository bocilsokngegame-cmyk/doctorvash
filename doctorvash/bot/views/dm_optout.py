from __future__ import annotations

import re
from typing import TYPE_CHECKING

import discord

from doctorvash.services.dm_concierge import set_user_opt_out

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


class DMOptOutDynamicButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"vash:dm_optout:(?P<guild_id>[0-9*]+)",
):
    def __init__(self, guild_id: str) -> None:
        super().__init__(
            discord.ui.Button(
                label="Hentikan Surat Kediaman Ini (Opt-Out)",
                emoji="🗝️",
                style=discord.ButtonStyle.secondary,
                custom_id=f"vash:dm_optout:{guild_id}",
            )
        )
        self.guild_id = guild_id

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ) -> DMOptOutDynamicButton:
        return cls(match.group("guild_id"))

    async def callback(self, interaction: discord.Interaction) -> None:
        bot: DoctorVashBot = interaction.client  # type: ignore[assignment]
        async with bot.db.session() as session:
            await set_user_opt_out(
                session,
                str(interaction.user.id),
                self.guild_id,
                opt_out=True,
            )
        await interaction.response.send_message(
            "🗝️ Baiklah, Tuan/Nyonya. Saya telah mencatat permohonan *Opt-Out* Anda. "
            "Layanan surat pribadi dari kediaman ini tidak akan lagi mengetuk pintu Anda. "
            "Anda dapat membukanya kembali kapan saja melalui `/dm optin`.",
            ephemeral=True,
        )


def build_optout_view(guild_id: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(DMOptOutDynamicButton(str(guild_id)))
    return view
