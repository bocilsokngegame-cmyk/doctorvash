# Panduan Deployment `doctorvash`: Wispbyte (Bot) + Vercel (Web)

Ekosistem **doctorvash** dipisahkan menjadi dua layanan yang berbagi **1 Database PostgreSQL** (dan opsional **1 Redis**):
1. **Vercel** menjalankan **Noir Concierge Web Dashboard** (`api/index.py` + `vercel.json`).
2. **Wispbyte** menjalankan **Discord Bot `doctorvash`** (`bot.py` atau `main.py --mode bot`) beserta `bootstrap.py` yang menginstal paket otomatis ke `.pypackages/`.

---

## 1. Siapkan Database Bersama (Neon / Supabase — Gratis)
Agar penukaran **Royal Suite** di website Vercel langsung aktif di Bot Wispbyte, keduanya **wajib memakai `DATABASE_URL` PostgreSQL yang sama**:
1. Buat project gratis di [Neon.tech](https://neon.tech) atau [Supabase](https://supabase.com).
2. Salin connection string PostgreSQL (contoh: `postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require`).
3. Anda tidak perlu mengubah format URL—`doctorvash` otomatis mengonversi `postgres://` / `postgresql://` menjadi `postgresql+asyncpg://` dan menangani parameter `sslmode` & pooler.
4. *(Opsional)* Buat database Redis gratis di [Upstash](https://upstash.com) dan masukkan `REDIS_URL=rediss://...` di kedua tempat agar bot langsung mengirim pengumuman ke server/DM saat kode Royal Suite ditukar di web.

---

## 2. Deploy Web Dashboard ke Vercel
1. Buka [Vercel](https://vercel.com/new) → **Import Git Repository** → pilih `bocilsokngegame-cmyk/doctorvash`.
2. Framework Preset biarkan terdeteksi otomatis (**FastAPI / Python** — menggunakan `pyproject.toml`, `uv.lock`, `vercel.json`, dan `api/index.py`).
3. Masuk ke **Settings → Environment Variables**, lalu salin variabel dari `SECRETS.local.txt` (atau `.env.vercel.example`):
   - `DISCORD_TOKEN`
   - `DISCORD_CLIENT_ID`
   - `DISCORD_CLIENT_SECRET`
   - `OWNER_DISCORD_ID`
   - `SESSION_SECRET` *(gunakan nilai acak yang sudah dibuat di `SECRETS.local.txt`)*
   - `DATABASE_URL` *(URL PostgreSQL Neon/Supabase)*
   - `PUBLIC_WEB_URL` *(misal `https://doctorvash.vercel.app`)*
   - `DISCORD_REDIRECT_URI` *(misal `https://doctorvash.vercel.app/auth/callback`)*
   - `DEMO_MODE=false` *(atau `true` jika ingin mencoba pratinjau tanpa OAuth2 terlebih dahulu)*
4. Klik **Deploy**, lalu uji endpoint `https://<domain-vercel-anda>/api/health`.
5. Di **Discord Developer Portal → OAuth2 → Redirects**, tambahkan `https://<domain-vercel-anda>/auth/callback`.

---

## 3. Upload & Jalankan Discord Bot di Wispbyte
Anda punya 2 cara untuk menaruh proyek ke server Python Wispbyte:
- **Cara A (Upload ZIP siap pakai):** Upload file `dist/doctorvash-wispbyte.zip` *(atau unduh artefak `doctorvash-wispbyte` dari tab GitHub Actions)* ke File Manager Wispbyte lalu klik **Unarchive**.
- **Cara B (Git Pull di Wispbyte):** Masukkan URL repo `https://github.com/bocilsokngegame-cmyk/doctorvash.git` di menu Git Wispbyte.

Kemudian atur di Panel Wispbyte:
1. **Startup File / App.py:** Atur ke `bot.py` *(atau `main.py` karena otomatis mendeteksi environment Wispbyte/Pterodactyl)*.
2. Upload atau buat file `.env` di root Wispbyte berdasarkan `SECRETS.local.txt` / `.env.wispbyte.example`:
   - `RUN_MODE=bot`
   - `DISCORD_TOKEN=...`
   - `DISCORD_CLIENT_ID=...`
   - `OWNER_DISCORD_ID=...`
   - `PUBLIC_WEB_URL=https://<domain-vercel-anda>`
   - `DATABASE_URL=<URL PostgreSQL yang sama dengan Vercel>`
3. Nyalakan server Wispbyte! Saat start pertama kali, `bootstrap.py` akan otomatis memasang dependensi dari `requirements-runtime.txt` ke `.pypackages/` (menghindari error `.local` read-only di Pterodactyl) lalu menyalakan bot.
4. Pada Discord Developer Portal → tab **Bot**, pastikan **Server Members Intent** dan **Message Content Intent** aktif.
