from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import discord
from sqlalchemy import select

from doctorvash.database.models import SocialProfile
from doctorvash.persona import vash_embed

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


class MarriageProposalView(discord.ui.View):
    def __init__(self, bot: DoctorVashBot, proposer_id: int, target_id: int) -> None:
        super().__init__(timeout=120)
        self.bot = bot
        self.proposer_id = proposer_id
        self.target_id = target_id

    @discord.ui.button(label="Terima Pinangan ⚜️", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, _btn: discord.ui.Button) -> None:
        if interaction.user.id != self.target_id:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Undangan sumpah setia ini bukan ditujukan kepada Anda.",
                ephemeral=True,
            )
            return

        now = datetime.now(UTC)
        async with self.bot.db.session() as session:
            for uid, spouse_id in (
                (str(self.proposer_id), str(self.target_id)),
                (str(self.target_id), str(self.proposer_id)),
            ):
                prof = (
                    await session.execute(select(SocialProfile).where(SocialProfile.user_id == uid))
                ).scalar_one_or_none()
                if prof is None:
                    prof = SocialProfile(user_id=uid)
                    session.add(prof)
                prof.spouse_user_id = spouse_id
                prof.married_at = now
            await session.commit()

        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

        await interaction.response.edit_message(
            embed=vash_embed(
                "⚜️ Ikrar Pernikahan Tercatat",
                f"Dengan tinta emas, ikrar agung antara <@{self.proposer_id}> dan <@{self.target_id}> "
                "kini resmi terpahat di aula utama. Selamat berbahagia, Tuan dan Nyonya yang terhormat!",
                is_premium=True,
            ),
            view=self,
        )

    @discord.ui.button(label="Tolak Dengan Santun", style=discord.ButtonStyle.secondary)
    async def decline(self, interaction: discord.Interaction, _btn: discord.ui.Button) -> None:
        if interaction.user.id != self.target_id:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Undangan sumpah setia ini bukan ditujukan kepada Anda.",
                ephemeral=True,
            )
            return
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(
            embed=vash_embed(
                "🕯️ Pinangan Ditutup dengan Anggun",
                f"<@{self.target_id}> menolak pinangan dengan penuh tata krama. "
                "Semoga persahabatan di kediaman tetap terjaga dengan mulia.",
            ),
            view=self,
        )


class PollView(discord.ui.View):
    def __init__(self, question: str, options: list[str]) -> None:
        super().__init__(timeout=None)
        self.question = question
        self.options = options[:4]
        self.votes: dict[int, int] = {}
        for idx, opt in enumerate(self.options):
            btn = discord.ui.Button(
                label=f"{idx + 1}. {opt[:70]}",
                style=discord.ButtonStyle.secondary,
                custom_id=f"vash:poll:{idx}",
            )
            btn.callback = self._make_callback(idx)  # type: ignore[method-assign]
            self.add_item(btn)

    def _make_callback(self, option_idx: int):
        async def _callback(interaction: discord.Interaction) -> None:
            self.votes[interaction.user.id] = option_idx
            await interaction.response.edit_message(embed=self.render_embed(), view=self)

        return _callback

    def render_embed(self) -> discord.Embed:
        counts = [0] * len(self.options)
        for chosen in self.votes.values():
            if 0 <= chosen < len(counts):
                counts[chosen] += 1
        total = max(1, len(self.votes))
        lines = []
        for idx, label in enumerate(self.options):
            pct = int(round(100 * counts[idx] / total)) if self.votes else 0
            bar = "█" * (pct // 10) + "░" * (10 - (pct // 10))
            lines.append(f"**{idx + 1}. {label}**\n`{bar}` {counts[idx]} suara ({pct}%)")
        return vash_embed(
            f"🕯️ Pemungutan Suara: {self.question}",
            "\n\n".join(lines) + f"\n\n*Total suara masuk: {len(self.votes)}*",
        )


class EmbedBuilderModal(discord.ui.Modal, title="Merancang Risalah Embed — doctorvash"):
    embed_title: discord.ui.TextInput[EmbedBuilderModal] = discord.ui.TextInput(
        label="Judul Risalah",
        placeholder="Pengumuman Resmi Aula Utama",
        max_length=120,
    )
    embed_body: discord.ui.TextInput[EmbedBuilderModal] = discord.ui.TextInput(
        label="Isi Pesan",
        style=discord.TextStyle.paragraph,
        placeholder="Tuan dan Nyonya yang terhormat...",
        max_length=2000,
    )
    accent_hex: discord.ui.TextInput[EmbedBuilderModal] = discord.ui.TextInput(
        label="Kode Warna Garis Samping (Hex Opsional)",
        placeholder="#E5E5E5",
        required=False,
        max_length=7,
    )

    def __init__(self, target_channel: discord.TextChannel, is_premium: bool) -> None:
        super().__init__()
        self.target_channel = target_channel
        self.is_premium = is_premium

    async def on_submit(self, interaction: discord.Interaction) -> None:
        emb = vash_embed(
            str(self.embed_title.value),
            str(self.embed_body.value),
            color_hex=str(self.accent_hex.value) if self.is_premium else None,
            is_premium=self.is_premium,
        )
        await self.target_channel.send(embed=emb)
        await interaction.response.send_message(
            f"✉️ Titah dilaksanakan, Tuan/Nyonya. Risalah embed telah disematkan di {self.target_channel.mention}.",
            ephemeral=True,
        )
