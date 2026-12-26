from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_ZIP = ROOT / "dist" / "doctorvash-wispbyte.zip"

INCLUDE_FILES = (
    "bot.py",
    "main.py",
    "bootstrap.py",
    "requirements.txt",
    "requirements-runtime.txt",
    "pyproject.toml",
    ".env.wispbyte.example",
    "DEPLOY.md",
    "README.md",
)

INCLUDE_DIRS = (
    "doctorvash",
    "prompts",
)

SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".venv", ".pypackages", "data", "dist"}


def build_wispbyte_zip() -> Path:
    OUT_ZIP.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_name in INCLUDE_FILES:
            src = ROOT / rel_name
            if src.is_file():
                zf.write(src, arcname=rel_name)
        for dir_name in INCLUDE_DIRS:
            base = ROOT / dir_name
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file():
                    continue
                if any(part in SKIP_PARTS for part in path.parts) or path.suffix == ".pyc":
                    continue
                zf.write(path, arcname=path.relative_to(ROOT).as_posix())
    return OUT_ZIP


if __name__ == "__main__":
    archive = build_wispbyte_zip()
    size_kb = archive.stat().st_size / 1024.0
    print(f"Created Wispbyte bundle: {archive} ({size_kb:.1f} KB)")
