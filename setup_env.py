"""Install portable FFmpeg & FFprobe from official yt-dlp/FFmpeg-Builds into bin/."""

from __future__ import annotations

import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BIN_DIR = BASE_DIR / "bin"
FFMPEG_ZIP_URL = (
    "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/"
    "ffmpeg-master-latest-win64-gpl.zip"
)


def download_ffmpeg() -> None:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = BIN_DIR / "ffmpeg.exe"
    ffprobe_exe = BIN_DIR / "ffprobe.exe"

    if ffmpeg_exe.is_file() and ffprobe_exe.is_file():
        print("[OK] bin/ffmpeg.exe and bin/ffprobe.exe already exist.")
        return

    zip_path = BASE_DIR / "ffmpeg-temp.zip"
    print(f"[INFO] Downloading portable FFmpeg from:\n       {FFMPEG_ZIP_URL}")

    def reporthook(block_num: int, block_size: int, total_size: int) -> None:
        if total_size > 0:
            pct = min(100.0, block_num * block_size * 100.0 / total_size)
            print(f"\r       Progress: {pct:5.1f}%", end="", flush=True)

    try:
        urllib.request.urlretrieve(FFMPEG_ZIP_URL, zip_path, reporthook=reporthook)
        print("\n[INFO] Extracting ffmpeg.exe and ffprobe.exe...")
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                name = Path(member).name
                if name in {"ffmpeg.exe", "ffprobe.exe"}:
                    with zf.open(member) as src, open(BIN_DIR / name, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        print("[OK] Portable FFmpeg installed to bin/")
    finally:
        if zip_path.exists():
            zip_path.unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.platform != "win32":
        print("[WARN] Non-Windows OS detected. Please install ffmpeg via your system package manager.")
        sys.exit(0)
    download_ffmpeg()
