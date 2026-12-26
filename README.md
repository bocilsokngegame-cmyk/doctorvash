# doctorvash — Pelayan Kepala Discord & Noir Concierge Web Dashboard (100% Python)

Ekosistem manajemen komunitas Discord **all-in-one** yang dibangun sepenuhnya menggunakan **Python 3.12+** (`discord.py`, `FastAPI`, `Jinja2`, `SQLAlchemy 2.0 Async`, dan `Pillow`) dengan persona **Master Butler / Luxury Concierge** puitis serta antarmuka web **Monochrome Editorial (*Noir Concierge*)**.

---

## Fitur Utama

- **Sambutan, Perpisahan & Custom Image Engine (`Pillow`):** Kartu gambar sambutan/perpisahan PNG beresolusi tinggi dengan avatar melingkar, variabel dinamis (`{user}`, `{mention}`, `{server}`, `{membercount}`, `{inviter}`), unggah gambar latar, serta kustomisasi **Royal Suite** (pilihan font *Serif Klasik*, *Kaligrafi Elegan*, *Modern* dan warna teks/bingkai/embed).
- **Panel Lencana Lengkap:** Reaction, Button, dan Dropdown Roles (mode *Normal*, *Unik*, *Verifikasi*, *Drop*), **Auto-Role** terpisah untuk *Tamu* (manusia) vs *Pelayan Otomatis* (bot) dengan jeda waktu, **Role Persistence (Sticky Roles)**, dan Self-Assignable Roles (`/role`).
- **Layanan DM Concierge:** Welcome DM, DM notifikasi moderasi/level, dan pengiriman surat resmi `/dm send` maupun dari Web Panel dengan *rate-limiter*, *audit log*, dan tombol *Opt-Out*.
- **Moderasi, Auto-Mod & Audit Logging:** `ban`, `unban`, `softban`, `kick`, `timeout`/`mute`, `unmute`, `warn`, `warnings`, `clear`, `slowmode`, `lock`/`unlock`, Auto-Mod (anti-spam, anti-link, anti-invite, anti-caps, anti-mass mention, kata terlarang, Regex & Anti-Raid Royal Suite), serta 6 saluran Audit Log.
- **Leveling, Ekonomi, Sosial & Hiburan:** XP teks + Voice XP, `/rank` PNG Rank Card, `/leaderboard`, Role Rewards, ekonomi *Koin Vash* (`/daily`, `/balance`, `/give`, `/shop`, `/buy`, `/inventory`), `/rep`, `/marry`, `/profile`, aksi GIF (`/hug`, `/pat`, `/slap`, `/poke`, `/cuddle`, `/kiss`), dan minigames (`/8ball`, `/coinflip`, `/dice`, `/slots`, `/ship`, `/meme`, `/quote`).
- **Utilitas & Notifikasi Sosial:** `/serverinfo`, `/userinfo`, `/avatar`, `/poll`, `/remind`, `/afk`, `/embed`, Starboard (`⭐`), Custom Commands (`!trigger`), pemantauan YouTube/Twitch/Reddit (`/feed`), AI Concierge (`/ask`), serta sistem **Royal Suite Redeem Code** sekali pakai (`VASH-XXXX-XXXX-XXXX`).

---

## Instalasi & Menjalankan Lokal

### 1. Siapkan Environment Python

```powershell
Set-Location "C:\Users\user\.gemini\antigravity\scratch\doctorvash"
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

### 2. Konfigurasi `.env`

Salin `.env.example` menjadi `.env`, lalu isi kredensial Discord Anda:
- `DISCORD_TOKEN` — Token Bot dari Discord Developer Portal (aktifkan *Server Members Intent* & *Message Content Intent*).
- `DISCORD_CLIENT_ID` & `DISCORD_CLIENT_SECRET` — Untuk login Discord OAuth2 (`http://localhost:8000/auth/callback`).
- `OWNER_DISCORD_ID` — Discord User ID Anda untuk hak akses `/genkey` dan `/admin/keys`.
- `DATABASE_URL` — Default `sqlite+aiosqlite:///./data/doctorvash.db` (atau `postgresql+asyncpg://...` untuk production).
- `REDIS_URL` — Opsional; otomatis menggunakan cache/event-bus memori lokal jika kosong.
- `DEMO_MODE=true` — Memungkinkan pratinjau penuh Dashboard & Portal Redeem secara lokal walau kredensial OAuth2 belum diisi.

### 3. Jalankan Bot & Web Dashboard

Jalankan Bot + Web Dashboard sekaligus dalam satu proses:

```powershell
.\.venv\Scripts\python.exe main.py --mode all
```

Atau jalankan terpisah / deploy ke produksi (**Wispbyte** untuk Bot + **Vercel** untuk Web Dashboard — lihat panduan lengkap di [DEPLOY.md](DEPLOY.md)):
- Hanya Web Dashboard (lokal / Vercel Serverless `api/index.py`): `.\.venv\Scripts\python.exe main.py --mode web`
- Hanya Discord Bot (lokal / Wispbyte `bot.py`): `.\.venv\Scripts\python.exe bot.py`
- Paketkan ZIP upload siap pakai untuk Wispbyte: `.\.venv\Scripts\python.exe scripts\pack_wispbyte.py`
- Terbitkan Kunci Emas Royal Suite dari terminal:
  `.\.venv\Scripts\python.exe main.py --gen-key --days 30 --note "Tamu VIP"`

Akses Web Dashboard lokal di `http://localhost:8000`.

---

## Verifikasi Otomatis

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check .
```
