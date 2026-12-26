from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from sqlalchemy import select

from doctorvash.database.models import EconomyAccount, GuildConfig, ShopItem, UserInventory
from doctorvash.database.repositories import get_or_create_guild_config
from doctorvash.persona import format_permission_error, vash_embed

if TYPE_CHECKING:
    from doctorvash.bot.client import DoctorVashBot


async def _get_or_create_account(
    session,
    *,
    cfg: GuildConfig,
    user_id: str,
) -> EconomyAccount:
    scope = "GLOBAL" if (cfg.economy_mode or "GUILD").upper() == "GLOBAL" else str(cfg.id)
    acc = (
        await session.execute(
            select(EconomyAccount).where(
                EconomyAccount.scope_key == scope,
                EconomyAccount.user_id == str(user_id),
            )
        )
    ).scalar_one_or_none()
    if acc is None:
        acc = EconomyAccount(scope_key=scope, user_id=str(user_id), balance=100)
        session.add(acc)
        await session.flush()
    return acc


class EconomyCog(commands.Cog):
    """Ekonomi Koin Vash: saldo, klaim harian, transfer, toko kediaman & inventaris."""

    def __init__(self, bot: DoctorVashBot) -> None:
        self.bot = bot

    shop_group = app_commands.Group(
        name="shop",
        description="Jelajahi butik kediaman, beli bingkisan, atau kelola etalase toko.",
        guild_only=True,
    )

    @app_commands.command(name="balance", description="Periksa pundi Koin Vash milik Anda atau tamu lain.")
    @app_commands.guild_only()
    async def balance(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        if not interaction.guild:
            return
        target = member or interaction.user
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            acc = await _get_or_create_account(session, cfg=cfg, user_id=str(target.id))
            await session.commit()
        await interaction.response.send_message(
            embed=vash_embed(
                f"{cfg.currency_emoji} Pundi {cfg.currency_name}",
                f"Tuan/Nyonya **{target.display_name}** saat ini menyimpan **{acc.balance:,} {cfg.currency_name}** "
                f"*(Rentetan harian: {acc.daily_streak} hari)*.",
            )
        )

    @app_commands.command(name="daily", description="Ambil jatah tunjangan harian Koin Vash Anda.")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        now = datetime.now(UTC)
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            if not cfg.economy_enabled:
                await interaction.response.send_message(
                    "Mohon maaf, Tuan/Nyonya. Modul ekonomi sedang dinonaktifkan oleh pengurus.", ephemeral=True
                )
                return
            acc = await _get_or_create_account(session, cfg=cfg, user_id=str(interaction.user.id))
            if acc.last_daily_at is not None:
                last = acc.last_daily_at.replace(tzinfo=UTC) if acc.last_daily_at.tzinfo is None else acc.last_daily_at
                elapsed = now - last
                if elapsed < timedelta(hours=24):
                    rem = timedelta(hours=24) - elapsed
                    hours, rem_sec = divmod(int(rem.total_seconds()), 3600)
                    mins = rem_sec // 60
                    await interaction.response.send_message(
                        f"🕯️ Sabarlah sejenak, Tuan/Nyonya. Tunjangan harian Anda baru tersedia kembali dalam **{hours} jam {mins} menit**.",
                        ephemeral=True,
                    )
                    return
                if elapsed <= timedelta(hours=48):
                    acc.daily_streak += 1
                else:
                    acc.daily_streak = 1
            else:
                acc.daily_streak = 1

            bonus = min(150, acc.daily_streak * 15)
            total_reward = max(25, int(cfg.daily_amount or 150)) + bonus
            acc.balance += total_reward
            acc.last_daily_at = now
            await session.commit()

        await interaction.response.send_message(
            embed=vash_embed(
                f"{cfg.currency_emoji} Tunjangan Harian Diterima",
                f"Dengan takzim saya serahkan **{total_reward:,} {cfg.currency_name}** "
                f"(termasuk bonus kesetiaan {bonus:,}) ke dalam pundi Anda, Tuan/Nyonya **{interaction.user.display_name}**.\n"
                f"Saldo kini: **{acc.balance:,} {cfg.currency_name}**.",
            )
        )

    @app_commands.command(name="give", description="Kirimkan Koin Vash dari pundi Anda kepada tamu lain.")
    @app_commands.guild_only()
    async def give(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        amount: app_commands.Range[int, 1, 1_000_000],
    ) -> None:
        if not interaction.guild:
            return
        if member.id == interaction.user.id or member.bot:
            await interaction.response.send_message(
                "Mohon maaf, Tuan/Nyonya. Anda tidak dapat mentransfer koin kepada diri sendiri atau pelayan otomatis.",
                ephemeral=True,
            )
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            sender_acc = await _get_or_create_account(session, cfg=cfg, user_id=str(interaction.user.id))
            if sender_acc.balance < amount:
                await interaction.response.send_message(
                    f"Mohon maaf, Tuan/Nyonya. Pundi Anda hanya berisi **{sender_acc.balance:,} {cfg.currency_name}**.",
                    ephemeral=True,
                )
                return
            recv_acc = await _get_or_create_account(session, cfg=cfg, user_id=str(member.id))
            sender_acc.balance -= amount
            recv_acc.balance += amount
            await session.commit()

        await interaction.response.send_message(
            embed=vash_embed(
                f"{cfg.currency_emoji} Penyerahan Koin Tercatat",
                f"Tuan/Nyonya {interaction.user.mention} menyerahkan **{amount:,} {cfg.currency_name}** kepada {member.mention}.",
            )
        )

    @shop_group.command(name="view", description="Lihat daftar bingkisan di butik kediaman.")
    async def shop_view(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            items = (
                await session.execute(
                    select(ShopItem).where(ShopItem.guild_id == str(interaction.guild.id))
                )
            ).scalars().all()
        if not items:
            await interaction.response.send_message(
                "Etalase butik kediaman masih kosong. Pengurus dapat menambah barang lewat `/shop add` atau Web Dashboard."
            )
            return
        lines = []
        for item in items:
            role_txt = f" *(Hadiah lencana <@&{item.role_id}>)*" if item.role_id else ""
            lines.append(
                f"`#{item.id}` **{item.name}** — **{item.price:,} {cfg.currency_name}**{role_txt}\n> {item.description}"
            )
        await interaction.response.send_message(
            embed=vash_embed(f"⚜️ Butik {interaction.guild.name}", "\n\n".join(lines))
        )

    @shop_group.command(name="add", description="(Admin) Tambahkan barang baru ke etalase butik kediaman.")
    async def shop_add(
        self,
        interaction: discord.Interaction,
        name: str,
        price: app_commands.Range[int, 1, 10_000_000],
        description: str = "Bingkisan eksklusif dari lemari besi hotel.",
        role: discord.Role | None = None,
    ) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message(format_permission_error("Manage Server"), ephemeral=True)
            return
        async with self.bot.db.session() as session:
            await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            item = ShopItem(
                guild_id=str(interaction.guild.id),
                name=name[:80],
                description=description,
                price=price,
                role_id=str(role.id) if role else None,
            )
            session.add(item)
            await session.commit()
            await session.refresh(item)
        await interaction.response.send_message(
            f"⚜️ Bingkisan **{item.name}** (`#{item.id}`) seharga **{price:,}** telah dipajang di butik.",
            ephemeral=True,
        )

    @shop_group.command(name="buy", description="Beli bingkisan dari butik kediaman menggunakan ID barang.")
    async def shop_buy(self, interaction: discord.Interaction, item_id: int) -> None:
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return
        async with self.bot.db.session() as session:
            cfg = await get_or_create_guild_config(session, str(interaction.guild.id), name=interaction.guild.name)
            item = (
                await session.execute(
                    select(ShopItem).where(
                        ShopItem.id == item_id, ShopItem.guild_id == str(interaction.guild.id)
                    )
                )
            ).scalar_one_or_none()
            if item is None:
                await interaction.response.send_message("Barang tersebut tidak tersedia di butik.", ephemeral=True)
                return
            acc = await _get_or_create_account(session, cfg=cfg, user_id=str(interaction.user.id))
            if acc.balance < item.price:
                await interaction.response.send_message(
                    f"Mohon maaf, Tuan/Nyonya. Anda memerlukan **{item.price:,} {cfg.currency_name}**.",
                    ephemeral=True,
                )
                return
            acc.balance -= item.price
            inv = (
                await session.execute(
                    select(UserInventory).where(
                        UserInventory.guild_id == str(interaction.guild.id),
                        UserInventory.user_id == str(interaction.user.id),
                        UserInventory.item_id == item.id,
                    )
                )
            ).scalar_one_or_none()
            if inv is None:
                session.add(
                    UserInventory(
                        guild_id=str(interaction.guild.id),
                        user_id=str(interaction.user.id),
                        item_id=item.id,
                        item_name=item.name,
                        quantity=1,
                    )
                )
            else:
                inv.quantity += 1
            await session.commit()

        if item.role_id and item.role_id.isdigit():
            role = interaction.guild.get_role(int(item.role_id))
            if role:
                try:
                    await interaction.user.add_roles(role, reason=f"Pembelian Butik #{item.id}")
                except discord.Forbidden:
                    pass

        await interaction.response.send_message(
            embed=vash_embed(
                "🛍️ Pembelian Berhasil",
                f"Terima kasih, Tuan/Nyonya **{interaction.user.display_name}**. "
                f"**{item.name}** telah ditambahkan ke dalam koper inventaris Anda.",
            )
        )

    @app_commands.command(name="inventory", description="Periksa daftar barang di koper inventaris Anda.")
    @app_commands.guild_only()
    async def inventory(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        if not interaction.guild:
            return
        target = member or interaction.user
        async with self.bot.db.session() as session:
            items = (
                await session.execute(
                    select(UserInventory).where(
                        UserInventory.guild_id == str(interaction.guild.id),
                        UserInventory.user_id == str(target.id),
                    )
                )
            ).scalars().all()
        if not items:
            await interaction.response.send_message(
                f"Koper inventaris milik **{target.display_name}** masih kosong."
            )
            return
        lines = [f"• **{it.item_name}** × `{it.quantity}`" for it in items]
        await interaction.response.send_message(
            embed=vash_embed(f"🧳 Koper Inventaris — {target.display_name}", "\n".join(lines))
        )


async def setup(bot: DoctorVashBot) -> None:
    await bot.add_cog(EconomyCog(bot))
