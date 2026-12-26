from __future__ import annotations

from pathlib import Path

import httpx

from doctorvash.config import BASE_DIR, Settings

SYSTEM_PROMPT_PATH: Path = BASE_DIR / "prompts" / "system_prompt.md"


def load_system_prompt() -> str:
    if SYSTEM_PROMPT_PATH.is_file():
        return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    return (
        "Anda adalah doctorvash, kepala pelayan hotel bintang lima berjiwa puitis. "
        "Sapa tamu dengan Tuan/Nyonya dan layani dengan elegan."
    )


class ConciergeAIService:
    """In-character doctorvash butler responder backed by system_prompt.md."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.system_prompt = load_system_prompt()

    async def reply(self, question: str, *, user_display: str = "Tamu Terhormat") -> str:
        prompt = question.strip()
        if self.settings.ai_api_key:
            base = (self.settings.ai_api_base or "https://api.openai.com/v1").rstrip("/")
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(
                        f"{base}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {self.settings.ai_api_key}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": self.settings.ai_model or "gpt-4o-mini",
                            "messages": [
                                {"role": "system", "content": self.system_prompt},
                                {
                                    "role": "user",
                                    "content": f"Tamu bernama {user_display} bertanya: {prompt}",
                                },
                            ],
                            "temperature": 0.6,
                            "max_tokens": 450,
                        },
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        choices = data.get("choices") or []
                        if choices:
                            content = choices[0].get("message", {}).get("content", "").strip()
                            if content:
                                return content
            except Exception:
                pass

        return self._deterministic_butler_reply(prompt, user_display)

    def _deterministic_butler_reply(self, prompt: str, user_display: str) -> str:
        lowered = prompt.lower()
        if any(k in lowered for k in ("premium", "royal", "redeem", "kode", "kunci", "harga", "bayar")):
            return (
                f"⚜️ Salam takzim, Tuan/Nyonya **{user_display}**. Mengenai keistimewaan **Royal Suite**:\n"
                "1. Silakan hubungi Pemilik melalui tautan **Server Support / DM Owner** pada halaman `/redeem` untuk memilih durasi paket (1 Bulan, 3 Bulan, 1 Tahun, atau Lifetime) dan menerima **Kode Redeem** sekali pakai (`VASH-XXXX-XXXX-XXXX`).\n"
                "2. Kunjungi portal `/redeem` di Web Dashboard **doctorvash**, masuk dengan akun Discord Anda, pilih kediaman tujuan, lalu putar Kunci Emas tersebut untuk aktivasi seketika."
            )
        if any(k in lowered for k in ("welcome", "sambutan", "kartu", "font", "gambar")):
            return (
                f"🕯️ Dengan senang hati, Tuan/Nyonya **{user_display}**. Lentera sambutan serta kartu bergambar "
                "dapat Anda rancang secara visual melalui **Editor Sambutan & Kartu** di Web Dashboard (`/dashboard/{serverId}`). "
                "Variabel dinamis yang tersedia meliputi `{user}`, `{mention}`, `{server}`, `{membercount}`, dan `{inviter}`."
            )
        if any(k in lowered for k in ("role", "lencana", "sticky", "autorole")):
            return (
                f"🎩 Tentu, Tuan/Nyonya **{user_display}**. Penataan lencana dapat dilakukan lewat perintah `/rolepanel`, `/role`, "
                "maupun menu **Panel Lencana** di dashboard—mendukung Reaction, Button, dan Dropdown dengan mode *Normal*, *Unik*, *Verifikasi*, dan *Drop*, serta *Auto-Role* dan *Role Persistence (Sticky Roles)*."
            )
        if any(k in lowered for k in ("dm", "surat", "opt-out", "optout")):
            return (
                "✉️ Layanan **DM Concierge** memungkinkan pengiriman surat resmi ke profil tamu melalui `/dm send` atau Web Panel (khusus Royal Suite), "
                "lengkap dengan pembatas anti-spam, catatan audit, serta tombol `/dm optout` bagi tamu yang menghendaki ketenangan."
            )
        return (
            f"🕯️ Salam hormat, Tuan/Nyonya **{user_display}**. Saya adalah **Vash**, Kepala Pelayan kediaman ini. "
            "Saya siap membantu tata kelola ruang jamuan melalui sambutan bergambar, penataan lencana (`/rolepanel`), layanan surat (`/dm`), "
            "penertiban (`/ban`, `/kick`, `/warn`, `/clear`), derajat tingkat (`/rank`), ekonomi (*Koin Vash*), hingga portal **Royal Suite** (`/premium`). "
            "Titah apakah yang dapat saya laksanakan untuk Anda hari ini?"
        )
