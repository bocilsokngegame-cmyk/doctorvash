from __future__ import annotations

import discord

from doctorvash.utils.security import parse_hex_color

# Classic Noir Concierge palette & allowed emojis (Brand Bible 2.5 - 2.6)
NOIR_OBSIDIAN = "#0A0A0A"
NOIR_CHARCOAL = "#141414"
NOIR_GRAPHITE = "#1F1F1F"
NOIR_BORDER = "#2A2A2A"
NOIR_IVORY = "#F5F5F0"
NOIR_SILVER = "#8E8E93"
NOIR_WHITE = "#FFFFFF"
NOIR_PLATINUM = "#E5E5E5"

ALLOWED_CLASSIC_EMOJIS = ("⚜️", "🕯️", "🗝️", "✉️", "🎩")

# Default Poetic Messages (Brand Bible Section 2.4 & PRD)
DEFAULT_WELCOME_MESSAGE = (
    "Selamat datang di aula megah **{server}**, Tuan/Nyonya **{user}**. "
    "Tirai telah disingkap dan lentera telah dinyalakan demi kehadiran Anda. "
    "Kini sebanyak **{membercount}** jiwa terhormat bernaung di bawah atap ini."
)

DEFAULT_GOODBYE_MESSAGE = (
    "Tirai perpisahan telah berlabuh bagi Tuan/Nyonya **{user}**. "
    "Lentera di serambi **{server}** akan selalu mengenang jejak langkah Anda. "
    "Kini tersisa **{membercount}** jiwa terhormat di kediaman ini."
)

DEFAULT_WELCOME_DM_MESSAGE = (
    "Salam takzim, Tuan/Nyonya **{user}**. Hamba, **Vash**, menyambut kehadiran Anda di kediaman **{server}**. "
    "Sudilah kiranya menelaah tata tertib aula utama agar kenyamanan seluruh tamu kehormatan senantiasa terjaga."
)

DEFAULT_LEVELUP_MESSAGE = (
    "Sebuah kehormatan, Tuan/Nyonya {mention}. Untaian kata Anda telah menyalakan lentera baru—"
    "martabat Anda kini naik menuju **Derajat Level {level}**."
)

ROLE_GRANT_TEMPLATE = (
    "Sebuah kehormatan, Tuan/Nyonya. Lencana **{role}** telah saya sematkan dengan rapi di kerah jubah Anda."
)

ROLE_REMOVE_TEMPLATE = (
    "Titah dilaksanakan, Tuan/Nyonya. Lencana **{role}** telah saya lepaskan dengan penuh takzim dari kerah jubah Anda."
)

MOD_ACTION_TEMPLATES: dict[str, str] = {
    "ban": (
        "Demi menjaga ketenteraman ruang jamuan ini, saya harus mengantar Tuan/Nyonya **{user}** "
        "keluar melewati gerbang utama secara permanen. Alasan: `{reason}`. Semoga angin malam membawa kedamaian di tempat lain."
    ),
    "unban": (
        "Gerbang kediaman kembali dibuka. Pencabutan pengasingan bagi **{user}** telah dicatat dengan tinta emas. Alasan: `{reason}`."
    ),
    "softban": (
        "Sebuah penertiban singkat telah dijalankan bagi Tuan/Nyonya **{user}** untuk membersihkan jejak risalah di serambi. Alasan: `{reason}`."
    ),
    "kick": (
        "Demi menjaga ketenteraman ruang jamuan ini, saya harus mengantar Tuan/Nyonya **{user}** "
        "keluar melewati gerbang utama. Alasan: `{reason}`. Semoga angin malam membawa kedamaian di tempat lain."
    ),
    "timeout": (
        "Mohon maaf, Tuan/Nyonya **{user}**, lentera suara Anda kami redupkan sejenak selama **{duration}**. Alasan: `{reason}`."
    ),
    "unmute": (
        "Kesunyian telah usai. Tuan/Nyonya **{user}** kini diperkenankan kembali bertutur kata di ruang jamuan. Alasan: `{reason}`."
    ),
    "warn": (
        "Sebuah catatan peringatan telah ditulis rapi untuk Tuan/Nyonya **{user}**. Alasan: `{reason}`. "
        "Kiranya tata krama kediaman senantiasa menjadi pegangan bersama."
    ),
    "clear": (
        "Ruang jamuan telah dibersihkan dengan sigap; sebanyak **{count}** risalah telah saya sapu dari serambi."
    ),
    "slowmode": (
        "Tempo percakapan di serambi ini kini diatur menjadi **{seconds} detik** antar-risalah demi ketenangan bersama."
    ),
    "lock": (
        "Pintu ruang jamuan ini telah saya kunci rapat atas titah pengurus kediaman. Alasan: `{reason}`."
    ),
    "unlock": (
        "Kunci telah diputar kembali; serambi ini terbuka bagi seluruh Tuan dan Nyonya yang terhormat."
    ),
}

ROYAL_SUITE_ACTIVATED_MESSAGE = (
    "🗝️ Kunci Emas telah diputar. Layanan **Royal Suite** untuk **{server}** kini resmi menyala. "
    "Seluruh pilihan huruf, aksen warna, dan keistimewaan penuh kini berada di ujung jari Tuan dan Nyonya."
)

ERROR_PERMISSION_TEMPLATE = (
    "Mohon maaf sebesar-besarnya, Tuan/Nyonya. Tangan saya terikat oleh aturan tata krama; "
    "Anda memerlukan izin `{permission}` sebelum saya dapat melaksanakan titah tersebut."
)

ERROR_BACKSTAGE_MESSAGE = (
    "Mohon maaf, terjadi kekeliruan kecil di balik tirai. Silakan coba sesaat lagi."
)

PREMIUM_LOCKED_COPY = (
    "Keistimewaan ini dikhususkan bagi pemegang kunci Royal Suite. "
    "Tukarkan kode Anda atau hubungi pemilik melalui Discord."
)


def hex_to_discord_color(hex_color: str | None, fallback: str = NOIR_BORDER) -> discord.Color:
    clean = parse_hex_color(hex_color or fallback, fallback=fallback)
    return discord.Color(int(clean.lstrip("#"), 16))


def vash_embed(
    title: str,
    description: str,
    *,
    color_hex: str | None = None,
    is_premium: bool = False,
    footer: str | None = None,
    thumbnail_url: str | None = None,
    image_url: str | None = None,
) -> discord.Embed:
    """Create an editorial Noir Concierge Discord Embed."""
    default_hex = NOIR_PLATINUM if is_premium else NOIR_BORDER
    color = hex_to_discord_color(color_hex or default_hex, fallback=default_hex)
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_footer(
        text=footer
        or ("⚜️ doctorvash • Royal Suite Concierge" if is_premium else "🕯️ doctorvash • Pelayan Kediaman")
    )
    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)
    if image_url:
        embed.set_image(url=image_url)
    return embed


def format_permission_error(permission_name: str) -> str:
    return ERROR_PERMISSION_TEMPLATE.format(permission=permission_name)
