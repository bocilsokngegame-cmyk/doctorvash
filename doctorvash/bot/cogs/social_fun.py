from __future__ import annotations

import hashlib
import random
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import discord
import httpx
from discord import app_commands
from discord.ext import commands
from sqlalchemy import select

from doctorvash.bot.views.interactive import MarriageProposalView
from doctorvash.database.models import EconomyAccount, MemberLevel, SocialProfile
from doctorvash.persona import vash_embed

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot

_EIGHTBALL_ANSWERS = [
    "Lentera emas bersinar terang; pertanda menunjukkan **Ya, dengan pasti**.",
    "Tirai nasib menyiratkan **Sangat mungkin terwujud**.",
    "Kabut masih menyelimuti lorong; **Tanyakanlah kembali sesaat lagi**.",
    "Tinta catatan belum mengering; **Belum dapat dipastikan**.",
    "Bintang di atas menara berbisik **Tidak, sebaiknya urungkan dahulu**.",
    "Gerbang kesempatan masih tertutup rapat; **Sangat diragukan**.",
]

_POETIC_QUOTES = [
    "“Tata krama adalah lentera yang tidak pernah padam bahkan di malam paling gelap sekalipun.” — *Doctor Vash*",
    "“Keanggunan sejati bukan terletak pada gemerlap emas, melainkan pada ketenangan saat badai tiba.” — *Arsip Noir Concierge*",
    "“Setiap tamu adalah kehormatan; setiap tutur kata adalah cerminan istana tempat kita bernaung.”",
    "“Kesabaran adalah kunci utama yang membuka ruang jamuan terindah.”",
]

_ACTION_COPY = {
    "hug": ("Pelukan Hangat", "memeluk dengan penuh kehangatan", "https://nekos.best/api/v2/hug"),
    "pat": ("Tepukan Lembut", "menepuk lembut puncak kepala", "https://nekos.best/api/v2/pat"),
    "slap": ("Tamparan Tata Krama", "melayangkan tamparan teguran kepada", "https://nekos.best/api/v2/slap"),
    "poke": ("Sentuhan Ringan", "mencolek bahu", "https://nekos.best/api/v2/poke"),
    "cuddle": ("Rangkulan Nyaman", "merangkul hangat", "https://nekos.best/api/v2/cuddle"),
    "kiss": ("Kecupan Takzim", "memberikan kecupan manis kepada", "https://nekos.best/api/v2/kiss"),
}


async def _fetch_action_gif(endpoint: str) -> str | None:
    try:
        async with httpx.AsyncClient(timeout=4.5) as client:
            resp = await client.get(endpoint)
            if resp.status_code == 200:
                results = resp.json().get("results") or []
                if results:
                    return results[0].get("url")
    except Exception:
        pass
    return None


class SocialFunCog(commands.Cog):
    """Sosial & Hiburan: Reputasi, Pernikahan, Profil, Aksi GIF & Minigames."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    async def _get_or_create_profile(self, session, user_id: str) -> SocialProfile:
        prof = (
            await session.execute(select(SocialProfile).where(SocialProfile.user_id == str(user_id)))
        ).scalar_one_or_none()
        if prof is None:
            prof = SocialProfile(user_id=str(user_id))
            session.add(prof)
            await session.flush()
        return prof

    @app_commands.command(name="rep", description="Anugerahkan 1 poin reputasi kehormatan kepada tamu lain.")
    async def rep(self, interaction: discord.Interaction, member: discord.Member) -> None:
        if member.id == interaction.user.id or member.bot:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Reputasi tidak dapat diberikan kepada diri sendiri atau pelayan otomatis.",
                ephemeral=True,
            )
            return
        now = datetime.now(UTC)
        async with self.bot.db.session() as session:
            giver = await self._get_or_create_profile(session, str(interaction.user.id))
            if giver.last_rep_at is not None:
                last = giver.last_rep_at.replace(tzinfo=UTC) if giver.last_rep_at.tzinfo is None else giver.last_rep_at
                if (now - last) < timedelta(hours=12):
                    rem = timedelta(hours=12) - (now - last)
                    hours = int(rem.total_seconds() // 3600)
                    mins = int((rem.total_seconds() % 3600) // 60)
                    await interaction.response.send_message(
                        f"🕯️ Sabar sejenak, Tuan/Nyonya. Pemberian reputasi berikutnya tersedia dalam **{hours} jam {mins} menit**.",
                        ephemeral=True,
                    )
                    return
            receiver = await self._get_or_create_profile(session, str(member.id))
            giver.last_rep_at = now
            receiver.reputation += 1
            await session.commit()

        await interaction.response.send_message(
            embed=vash_embed(
                "⚜️ Pujian Kehormatan Tercatat",
                f"Tuan/Nyonya {interaction.user.mention} menganugerahkan **+1 Reputasi** kepada {member.mention}.\n"
                f"Total Reputasi kini: **{receiver.reputation}**.",
            )
        )

    @app_commands.command(name="marry", description="Ajukan pinangan resmi untuk mengikat janji di kediaman ini.")
    async def marry(self, interaction: discord.Interaction, partner: discord.Member) -> None:
        if partner.id == interaction.user.id or partner.bot:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Anda hanya dapat meminang tamu kehormatan lain.", ephemeral=True
            )
            return
        async with self.bot.db.session() as session:
            p1 = await self._get_or_create_profile(session, str(interaction.user.id))
            p2 = await self._get_or_create_profile(session, str(partner.id))
            await session.commit()
            if p1.spouse_user_id or p2.spouse_user_id:
                await interaction.response.send_message(
                    "Mohon maaf, Tuan/Nyonya. Salah satu pihak masih terikat sumpah pernikahan yang sah.",
                    ephemeral=True,
                )
                return

        view = MarriageProposalView(self.bot, interaction.user.id, partner.id)
        await interaction.response.send_message(
            content=partner.mention,
            embed=vash_embed(
                "⚜️ Undangan Sumpah Setia",
                f"Dengan penuh takzim, Tuan/Nyonya {interaction.user.mention} mengulurkan cincin kehormatan kepada {partner.mention}.\n"
                "Apakah Anda berkenan menerima ikatan pernikahan ini?",
            ),
            view=view,
        )

    @app_commands.command(name="divorce", description="Akhiri ikatan pernikahan secara baik-baik.")
    async def divorce(self, interaction: discord.Interaction) -> None:
        async with self.bot.db.session() as session:
            prof = await self._get_or_create_profile(session, str(interaction.user.id))
            if not prof.spouse_user_id:
                await interaction.response.send_message(
                    "Anda saat ini tidak sedang terikat dalam pernikahan, Tuan/Nyonya.", ephemeral=True
                )
                return
            spouse_id = prof.spouse_user_id
            spouse = await self._get_or_create_profile(session, spouse_id)
            prof.spouse_user_id = None
            prof.married_at = None
            spouse.spouse_user_id = None
            spouse.married_at = None
            await session.commit()

        await interaction.response.send_message(
            embed=vash_embed(
                "🕯️ Lembaran Baru Dibuka",
                f"Ikatan pernikahan antara {interaction.user.mention} dan <@{spouse_id}> telah diselesaikan secara damai.",
            )
        )

    @app_commands.command(name="setbio", description="Ubah kutipan biografi pada kartu profil Anda.")
    async def setbio(self, interaction: discord.Interaction, bio: str) -> None:
        async with self.bot.db.session() as session:
            prof = await self._get_or_create_profile(session, str(interaction.user.id))
            prof.bio = bio[:250]
            await session.commit()
        await interaction.response.send_message(
            "✉️ Biografi kehormatan Anda telah diperbarui dengan tinta emas.", ephemeral=True
        )

    @app_commands.command(name="profile", description="Lihat profil lengkap seorang tamu kehormatan.")
    async def profile(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        target = member or interaction.user
        async with self.bot.db.session() as session:
            prof = await self._get_or_create_profile(session, str(target.id))
            lvl = None
            coins = 0
            if interaction.guild:
                lvl = (
                    await session.execute(
                        select(MemberLevel).where(
                            MemberLevel.guild_id == str(interaction.guild.id),
                            MemberLevel.user_id == str(target.id),
                        )
                    )
                ).scalar_one_or_none()
                acc = (
                    await session.execute(
                        select(EconomyAccount).where(
                            EconomyAccount.scope_key == str(interaction.guild.id),
                            EconomyAccount.user_id == str(target.id),
                        )
                    )
                ).scalar_one_or_none()
                coins = acc.balance if acc else 100
            await session.commit()

        spouse_txt = f"<@{prof.spouse_user_id}>" if prof.spouse_user_id else "Belum Menikah"
        level_txt = f"Derajat {lvl.level} ({lvl.total_xp:,} XP)" if lvl else "Derajat 0 (0 XP)"
        desc = (
            f"*{prof.bio}*\n\n"
            f"**Reputasi:** `{prof.reputation}`\n"
            f"**Derajat:** {level_txt}\n"
            f"**Pundi Koin:** `{coins:,}`\n"
            f"**Pasangan:** {spouse_txt}"
        )
        await interaction.response.send_message(
            embed=vash_embed(
                f"🎩 Kartu Tamu — {target.display_name}",
                desc,
                thumbnail_url=str(target.display_avatar.url),
            )
        )

    async def _send_gif_action(
        self, interaction: discord.Interaction, action_key: str, target: discord.Member
    ) -> None:
        title, verb, endpoint = _ACTION_COPY[action_key]
        await interaction.response.defer()
        gif_url = await _fetch_action_gif(endpoint)
        await interaction.followup.send(
            embed=vash_embed(
                f"🕯️ {title}",
                f"Tuan/Nyonya {interaction.user.mention} {verb} {target.mention}.",
                image_url=gif_url,
            )
        )

    @app_commands.command(name="hug", description="Berikan pelukan hangat kepada tamu lain.")
    async def hug(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._send_gif_action(interaction, "hug", member)

    @app_commands.command(name="pat", description="Berikan tepukan lembut di kepala tamu lain.")
    async def pat(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._send_gif_action(interaction, "pat", member)

    @app_commands.command(name="slap", description="Layangkan tamparan sandiwara kepada tamu lain.")
    async def slap(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._send_gif_action(interaction, "slap", member)

    @app_commands.command(name="poke", description="Colek tamu lain secara sopan.")
    async def poke(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._send_gif_action(interaction, "poke", member)

    @app_commands.command(name="cuddle", description="Rangkul tamu lain dengan hangat.")
    async def cuddle(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._send_gif_action(interaction, "cuddle", member)

    @app_commands.command(name="kiss", description="Berikan kecupan manis kepada tamu lain.")
    async def kiss(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await self._send_gif_action(interaction, "kiss", member)

    @app_commands.command(name="8ball", description="Tanyakan ramalan bola kristal kepada Doctor Vash.")
    async def eightball(self, interaction: discord.Interaction, question: str) -> None:
        answer = random.choice(_EIGHTBALL_ANSWERS)
        await interaction.response.send_message(
            embed=vash_embed("🕯️ Bola Kristal Concierge", f"**Pertanyaan:** {question}\n**Sabda:** {answer}")
        )

    @app_commands.command(name="coinflip", description="Lempar koin perak untuk menentukan keputusan.")
    async def coinflip(self, interaction: discord.Interaction) -> None:
        side = random.choice(("Kepala (Mahkota)", "Ekor (Lentera)"))
        await interaction.response.send_message(
            embed=vash_embed("🗝️ Lemparan Koin Perak", f"Koin mendarat pada sisi: **{side}**.")
        )

    @app_commands.command(name="dice", description="Gulirkan dadu gading (default 6 sisi).")
    async def dice(
        self, interaction: discord.Interaction, sides: app_commands.Range[int, 2, 1000] = 6
    ) -> None:
        roll = random.randint(1, sides)
        await interaction.response.send_message(
            embed=vash_embed("🎩 Dadu Gading", f"Angka yang muncul pada dadu `{sides}` sisi adalah **{roll}**.")
        )

    @app_commands.command(name="slots", description="Putar mesin keberuntungan klasik kediaman.")
    async def slots(self, interaction: discord.Interaction) -> None:
        icons = ["⚜️", "🕯️", "🗝️", "🎩", "✉️", "💎"]
        reels = [random.choice(icons) for _ in range(3)]
        jackpot = len(set(reels)) == 1
        pair = len(set(reels)) == 2
        outcome = (
            "⚜️ **JACKPOT AGUNG!** Tiga simbol selaras sempurna!"
            if jackpot
            else ("✨ **Nyaris Sempurna!** Dua simbol selaras." if pair else "🕯️ Belum beruntung kali ini, Tuan/Nyonya.")
        )
        await interaction.response.send_message(
            embed=vash_embed("🎩 Mesin Keberuntungan", f"# `[ {' | '.join(reels)} ]`\n\n{outcome}")
        )

    @app_commands.command(name="ship", description="Ukur tingkat keserasian antara dua tamu kehormatan.")
    async def ship(
        self,
        interaction: discord.Interaction,
        first: discord.Member,
        second: discord.Member | None = None,
    ) -> None:
        second_member = second or interaction.user
        ids = sorted([str(first.id), str(second_member.id)])
        digest = hashlib.sha256(f"{ids[0]}:{ids[1]}".encode()).hexdigest()
        score = int(digest[:4], 16) % 101
        bar = "█" * (score // 10) + "░" * (10 - (score // 10))
        await interaction.response.send_message(
            embed=vash_embed(
                "⚜️ Neraca Keserasian",
                f"{first.mention} & {second_member.mention}\n\n`{bar}` **{score}%**",
            )
        )

    @app_commands.command(name="meme", description="Sajikan hiburan gambar ringan di ruang santai.")
    async def meme(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get("https://meme-api.com/gimme")
                if resp.status_code == 200:
                    data = resp.json()
                    await interaction.followup.send(
                        embed=vash_embed(
                            f"🎩 {data.get('title', 'Hiburan Kediaman')}",
                            f"Sumber: `r/{data.get('subreddit', 'memes')}`",
                            image_url=data.get("url"),
                        )
                    )
                    return
        except Exception:
            pass
        await interaction.followup.send(
            embed=vash_embed("🎩 Hiburan Kediaman", random.choice(_POETIC_QUOTES))
        )

    @app_commands.command(name="quote", description="Petik mutiara kata puitis dari perpustakaan kediaman.")
    async def quote(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            embed=vash_embed("🕯️ Kutipan Perpustakaan Noir", random.choice(_POETIC_QUOTES))
        )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(SocialFunCog(bot))
