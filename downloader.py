from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from urllib.parse import parse_qs, urlparse

import yt_dlp
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TDRC, TIT2, TPE1

BASE_DIR = Path(__file__).resolve().parent
BIN_DIR = BASE_DIR / "bin"
SETTINGS_FILE = BASE_DIR / "settings.json"
HISTORY_FILE = BASE_DIR / "history.json"
DOWNLOADED_INDEX_FILE = BASE_DIR / "downloaded_index.json"


def get_default_download_dir() -> Path:
    """Resolve the user's system Music folder (Windows Known Folder API), falling back to ./downloads."""
    if sys.platform == "win32":
        try:
            guid = (ctypes.c_byte * 16).from_buffer_copy(
                uuid.UUID("{4BD8D571-6D19-48D3-BE97-422220080E43}").bytes_le
            )
            ptr = ctypes.c_void_p()
            rc = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr))
            if rc == 0 and ptr.value:
                try:
                    music_path = Path(ctypes.wstring_at(ptr.value))
                    if not music_path.is_dir():
                        music_path.mkdir(parents=True, exist_ok=True)
                    return music_path
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(ptr)
        except Exception:
            pass

    home_music = Path.home() / "Music"
    try:
        if not home_music.is_dir():
            home_music.mkdir(parents=True, exist_ok=True)
        return home_music
    except Exception:
        fallback = BASE_DIR / "downloads"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


DEFAULT_DOWNLOAD_DIR = get_default_download_dir()

AUDIO_QUALITY_OPTIONS = [
    {"value": "320", "label": "320 kbps", "desc": "極致音質"},
    {"value": "256", "label": "256 kbps", "desc": "高音質"},
    {"value": "192", "label": "192 kbps", "desc": "標準推薦"},
    {"value": "128", "label": "128 kbps", "desc": "輕量檔案"},
]

VIDEO_HEIGHT_LABELS = {
    2160: ("2160p", "4K UHD"),
    1440: ("1440p", "2K QHD"),
    1080: ("1080p", "Full HD"),
    720: ("720p", "HD"),
    480: ("480p", "標清"),
    360: ("360p", "流暢"),
    240: ("240p", "低畫質"),
}

PLAYLIST_VIDEO_QUALITIES = [
    {"value": "best", "label": "最高畫質", "desc": "自動選擇最佳解析度"},
    {"value": "2160", "label": "2160p", "desc": "4K UHD"},
    {"value": "1440", "label": "1440p", "desc": "2K QHD"},
    {"value": "1080", "label": "1080p", "desc": "Full HD"},
    {"value": "720", "label": "720p", "desc": "HD"},
    {"value": "480", "label": "480p", "desc": "標清"},
    {"value": "360", "label": "360p", "desc": "流暢"},
]

MAX_PLAYLIST_ITEMS = 5000
MAX_MIX_ITEMS = 200
HISTORY_LIMIT = 1000

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _SilentLogger:
    """Prevents yt-dlp from writing to stdout/stderr (critical under pythonw.exe)."""

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


class DownloadCancelled(Exception):
    """Raised when a user cancels an in-progress download."""


def find_ffmpeg_exe() -> Path | None:
    local_exe = BIN_DIR / "ffmpeg.exe"
    if local_exe.is_file():
        return local_exe
    found = shutil.which("ffmpeg")
    return Path(found) if found else None


def find_ffmpeg_dir() -> str | None:
    exe = find_ffmpeg_exe()
    return str(exe.parent) if exe else None


def find_node_path() -> str | None:
    found = shutil.which("node")
    if found:
        return found
    candidates = [
        Path(r"C:\Program Files\nodejs\node.exe"),
        Path(r"C:\Program Files (x86)\nodejs\node.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def patch_windows_subprocess_no_window() -> None:
    """Prevent console windows from flashing when yt-dlp runs ffmpeg/node under pythonw.exe."""
    if sys.platform != "win32" or not CREATE_NO_WINDOW:
        return
    try:
        from yt_dlp.utils import _utils as ydl_utils

        orig_popen = ydl_utils.Popen

        if getattr(orig_popen, "_patched_no_window", False):
            return

        class SilentPopen(orig_popen):
            def __init__(self, *args, **kwargs):
                kwargs["creationflags"] = kwargs.get("creationflags", 0) | CREATE_NO_WINDOW
                super().__init__(*args, **kwargs)

        SilentPopen._patched_no_window = True  # type: ignore[attr-defined]
        ydl_utils.Popen = SilentPopen
        yt_dlp.utils.Popen = SilentPopen
    except Exception:
        pass


patch_windows_subprocess_no_window()


def sanitize_filename(name: str, max_len: int = 120) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(".")
    if not cleaned:
        cleaned = "youtube_media"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or "youtube_media"


def get_unique_path(directory: Path, stem: str, ext: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    ext = ext.lstrip(".")
    candidate = directory / f"{stem}.{ext}"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        candidate = directory / f"{stem} ({idx}).{ext}"
        if not candidate.exists():
            return candidate
        idx += 1


def format_duration(seconds: Any) -> str:
    if seconds is None:
        return "未知"
    try:
        total = int(round(float(seconds)))
    except (TypeError, ValueError):
        return "未知"
    if total <= 0:
        return "00:00"
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_bytes(num_bytes: Any) -> str:
    if not num_bytes:
        return ""
    try:
        val = float(num_bytes)
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return ""
    units = ["B", "KB", "MB", "GB"]
    idx = 0
    while val >= 1024 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    return f"{val:.1f} {units[idx]}" if idx >= 2 else f"{val:.0f} {units[idx]}"


def format_upload_date(upload_date: str | None) -> str:
    if not upload_date or len(upload_date) != 8 or not upload_date.isdigit():
        return ""
    return f"{upload_date[:4]}/{upload_date[4:6]}/{upload_date[6:8]}"


def friendly_error(err: Exception) -> str:
    msg = str(err).strip()
    lower = msg.lower()
    if "private video" in lower:
        return "此影片為私人影片，無法下載。"
    if "the playlist does not exist" in lower or "playlist does not exist" in lower:
        return "找不到此播放清單，可能已被刪除或設為私人清單。"
    if "this playlist type is unviewable" in lower:
        return "此類型的播放清單（例如私人或系統清單）無法公開讀取。"
    if "video unavailable" in lower or "this video is not available" in lower:
        return "此影片無法使用或已被移除。"
    if "sign in to confirm your age" in lower or "age-restricted" in lower:
        return "此影片有年齡限制，需要登入驗證。"
    if "members-only" in lower or "join this channel" in lower:
        return "此影片為頻道會員專屬內容。"
    if "is not a valid url" in lower or "unsupported url" in lower:
        return "網址格式不正確，請貼上有效的 YouTube 或 YouTube Music 連結。"
    if "ffmpeg" in lower and ("not found" in lower or "not installed" in lower):
        return "找不到 FFmpeg 轉檔工具，請確認 bin 資料夾內包含 ffmpeg.exe。"
    if "timed out" in lower or "unable to download webpage" in lower or "connection" in lower:
        return "網路連線逾時或無法連線到 YouTube，請檢查網路後重試。"
    # Strip ANSI codes and noisy yt-dlp prefix
    msg = re.sub(r"\x1b\[[0-9;]*m", "", msg)
    msg = re.sub(r"^ERROR:\s*(\[youtube[^\]]*\]\s*[^:]+:\s*)?", "", msg)
    return msg[:220] if msg else "發生未知錯誤，請重試。"


def clean_artist_and_title(info: dict[str, Any]) -> tuple[str, str, str]:
    raw_title = (info.get("title") or "").strip()
    raw_channel = (info.get("channel") or info.get("uploader") or "").strip()
    if raw_channel.endswith(" - Topic"):
        raw_channel = raw_channel[: -len(" - Topic")].strip()

    track = (info.get("track") or "").strip()
    artist = (info.get("artist") or info.get("creator") or "").strip()
    album = (info.get("album") or "").strip()

    if track and artist:
        return track, artist, album

    if not artist and " - " in raw_title:
        parts = raw_title.split(" - ", 1)
        left, right = parts[0].strip(), parts[1].strip()
        if 1 <= len(left) <= 50 and len(right) >= 1:
            return track or right, left, album

    return track or raw_title, artist or raw_channel, album


def extract_video_qualities(info: dict[str, Any]) -> list[dict[str, Any]]:
    formats = info.get("formats") or []
    best_audio_size = 0
    for fmt in formats:
        if fmt.get("vcodec") == "none" and fmt.get("acodec") not in (None, "none"):
            sz = fmt.get("filesize") or fmt.get("filesize_approx") or 0
            if sz > best_audio_size:
                best_audio_size = sz

    height_best_size: dict[int, int] = {}
    available_heights: set[int] = set()
    for fmt in formats:
        vcodec = fmt.get("vcodec")
        height = fmt.get("height")
        if vcodec in (None, "none") or not isinstance(height, int) or height < 240:
            continue
        # Snap close heights to standard tier
        tier = None
        for std in (2160, 1440, 1080, 720, 480, 360, 240):
            if abs(height - std) <= 40:
                tier = std
                break
        if tier is None:
            continue
        available_heights.add(tier)
        sz = fmt.get("filesize") or fmt.get("filesize_approx") or 0
        # Prefer h264 size estimate for <=1080p when available
        is_avc = str(fmt.get("vcodec") or "").startswith("avc1")
        if tier not in height_best_size or (tier <= 1080 and is_avc and sz > 0) or (sz > height_best_size[tier] and not is_avc):
            if sz > 0:
                height_best_size[tier] = sz

    options: list[dict[str, Any]] = [
        {"value": "best", "label": "最高畫質", "desc": "自動選擇最佳解析度"}
    ]

    ordered_heights = sorted(available_heights, reverse=True)
    if not ordered_heights:
        ordered_heights = [1080, 720, 480, 360]

    for h in ordered_heights:
        label, desc = VIDEO_HEIGHT_LABELS.get(h, (f"{h}p", "MP4"))
        est_size = ""
        if h in height_best_size and height_best_size[h] > 0:
            est_size = format_bytes(height_best_size[h] + best_audio_size)
        options.append(
            {
                "value": str(h),
                "label": label,
                "desc": f"{desc} · 約 {est_size}" if est_size else desc,
            }
        )
    return options


def build_base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        "noplaylist": True,
        "nocolor": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
    }
    ffmpeg_dir = find_ffmpeg_dir()
    if ffmpeg_dir:
        opts["ffmpeg_location"] = ffmpeg_dir

    js_runtimes: dict[str, dict[str, str]] = {"deno": {}}
    node_path = find_node_path()
    if node_path:
        js_runtimes["node"] = {"path": node_path}
    opts["js_runtimes"] = js_runtimes
    return opts


def validate_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("請先貼上 YouTube 影片或音樂連結。")
    if not re.match(r"^https?://", cleaned, re.IGNORECASE):
        if "youtube.com" in cleaned or "youtu.be" in cleaned:
            cleaned = "https://" + cleaned
        else:
            raise ValueError("請輸入完整的 http:// 或 https:// 連結。")
    return cleaned


def parse_youtube_url_hints(url: str) -> dict[str, Any]:
    """Detect whether a URL is a pure playlist, a video inside a playlist, or a single video."""
    parsed = urlparse(url)
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "").lower().rstrip("/")
    qs = parse_qs(parsed.query)
    list_id = (qs.get("list") or [""])[0].strip()
    video_id = (qs.get("v") or [""])[0].strip()

    is_yt = any(d in host for d in ("youtube.com", "youtu.be"))
    has_video = bool(video_id) or (
        "youtu.be" in host and bool(path.strip("/"))
    ) or path.startswith("/shorts/")
    is_pure_playlist = is_yt and bool(list_id) and (path == "/playlist" or not has_video)
    is_mix = list_id.upper().startswith("RD")
    playlist_url = ""
    if list_id and is_yt:
        if is_mix:
            playlist_url = url
        else:
            base_host = "music.youtube.com" if "music.youtube.com" in host else "www.youtube.com"
            playlist_url = f"https://{base_host}/playlist?list={list_id}"

    return {
        "list_id": list_id,
        "has_playlist": bool(list_id and is_yt),
        "has_video": has_video,
        "is_pure_playlist": is_pure_playlist,
        "is_mix": is_mix,
        "playlist_url": playlist_url,
    }


def _pick_thumbnail(info: dict[str, Any], video_id: str = "") -> str:
    thumb = (info.get("thumbnail") or "").strip()
    if thumb:
        return thumb
    thumbs = info.get("thumbnails") or []
    for item in reversed(thumbs):
        u = (item.get("url") or "").strip() if isinstance(item, dict) else ""
        if u:
            return u
    if video_id:
        return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return ""


def extract_video_id(url: str) -> str:
    """Extract YouTube video ID from watch, youtu.be, or shorts URLs."""
    if not url:
        return ""
    try:
        parsed = urlparse(url)
    except Exception:
        return ""
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "").strip("/")
    qs = parse_qs(parsed.query)
    if "youtube.com" in host:
        vid = (qs.get("v") or [""])[0].strip()
        if vid:
            return vid
        if path.startswith("shorts/"):
            return path.split("/", 1)[1].split("/")[0].strip()
    if "youtu.be" in host and path:
        return path.split("/")[0].strip()
    return ""


class DownloadedIndex:
    """Persistent index of downloaded (output_dir, format, video_id) -> file_path."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, str]] = self._load()

    def _load(self) -> dict[str, dict[str, str]]:
        if not DOWNLOADED_INDEX_FILE.is_file():
            return {}
        try:
            raw = json.loads(DOWNLOADED_INDEX_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
        return {}

    def _save(self) -> None:
        try:
            DOWNLOADED_INDEX_FILE.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @staticmethod
    def _bucket_key(output_dir: Path, fmt: str) -> str:
        try:
            norm = str(output_dir.resolve()).lower()
        except Exception:
            norm = str(output_dir).lower()
        return f"{norm}|{fmt.lower()}"

    def record(self, output_dir: Path, fmt: str, video_id: str, file_path: Path) -> None:
        if not video_id:
            return
        key = self._bucket_key(output_dir, fmt)
        with self._lock:
            bucket = self._data.setdefault(key, {})
            if bucket.get(video_id) != str(file_path):
                bucket[video_id] = str(file_path)
                self._save()

    def record_many(self, entries: list[tuple[Path, str, str, Path]]) -> None:
        if not entries:
            return
        changed = False
        with self._lock:
            for output_dir, fmt, video_id, file_path in entries:
                if not video_id:
                    continue
                key = self._bucket_key(output_dir, fmt)
                bucket = self._data.setdefault(key, {})
                fp_str = str(file_path)
                if bucket.get(video_id) != fp_str:
                    bucket[video_id] = fp_str
                    changed = True
            if changed:
                self._save()

    def get_existing_ids(self, output_dir: Path, fmt: str) -> dict[str, Path]:
        key = self._bucket_key(output_dir, fmt)
        result: dict[str, Path] = {}
        with self._lock:
            bucket = dict(self._data.get(key) or {})
        for vid, fp_str in bucket.items():
            p = Path(fp_str)
            if p.is_file():
                result[vid] = p
        return result


def scan_folder_media_files(directory: Path, fmt: str) -> dict[str, Path]:
    """Return lowercase filename -> Path for existing media files of `fmt` in `directory`."""
    found: dict[str, Path] = {}
    if not directory.is_dir():
        return found
    suffix = f".{fmt.lower()}"
    try:
        for entry in directory.iterdir():
            if entry.is_file() and entry.suffix.lower() == suffix:
                found[entry.name.lower()] = entry
    except Exception:
        pass
    return found


def resolve_playlist_output_dir(base_dir: Path, playlist_title: str, create_subfolder: bool) -> Path:
    resolved_base = base_dir.resolve()
    if create_subfolder and playlist_title:
        safe_sub = sanitize_filename(playlist_title, max_len=80)
        candidate = (resolved_base / safe_sub).resolve()
        if candidate.parent == resolved_base:
            return candidate
    return resolved_base


def match_existing_file(
    item: dict[str, Any],
    fmt: str,
    existing_ids: dict[str, Path],
    existing_files: dict[str, Path],
) -> Path | None:
    vid = (item.get("id") or "").strip() or extract_video_id(item.get("url") or "")
    if vid and vid in existing_ids:
        return existing_ids[vid]

    ext = fmt.lower()
    stems: list[str] = []
    for field in ("meta_title", "suggested_title", "title"):
        val = (item.get(field) or "").strip()
        if val and val not in stems:
            stems.append(val)
    for stem in stems:
        fname = f"{sanitize_filename(stem)}.{ext}".lower()
        if fname in existing_files:
            return existing_files[fname]
    return None


def _inspect_playlist(cleaned_url: str, hints: dict[str, Any]) -> dict[str, Any]:
    target_url = hints["playlist_url"] or cleaned_url
    max_limit = MAX_MIX_ITEMS if hints["is_mix"] else MAX_PLAYLIST_ITEMS
    opts = build_base_ydl_opts()
    opts.update(
        {
            "skip_download": True,
            "noplaylist": False,
            "extract_flat": "in_playlist",
            "playlistend": max_limit + 1,
        }
    )

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
    except Exception as exc:
        raise RuntimeError(friendly_error(exc)) from exc

    if not info:
        raise RuntimeError("無法讀取播放清單資訊，請確認網址是否公開且有效。")

    raw_entries = list(info.get("entries") or [])
    truncated = len(raw_entries) > max_limit
    if truncated:
        raw_entries = raw_entries[:max_limit]

    items: list[dict[str, Any]] = []
    skipped_count = 0
    total_duration = 0
    unavail_titles = {"[private video]", "[deleted video]", "private video", "deleted video"}

    for idx, entry in enumerate(raw_entries, start=1):
        if not entry or not isinstance(entry, dict):
            skipped_count += 1
            continue

        title = (entry.get("title") or "").strip()
        if not title or title.lower() in unavail_titles:
            skipped_count += 1
            continue

        vid = (entry.get("id") or "").strip()
        entry_url = (entry.get("url") or entry.get("webpage_url") or "").strip()
        if entry_url and not re.match(r"^https?://", entry_url, re.IGNORECASE):
            if vid:
                entry_url = f"https://www.youtube.com/watch?v={vid}"
            else:
                entry_url = f"https://www.youtube.com/watch?v={entry_url}"
        elif not entry_url and vid:
            entry_url = f"https://www.youtube.com/watch?v={vid}"

        if not entry_url:
            skipped_count += 1
            continue

        dur = entry.get("duration")
        if isinstance(dur, (int, float)) and dur > 0:
            total_duration += int(round(dur))

        channel = (entry.get("channel") or entry.get("uploader") or "").strip()
        if channel.endswith(" - Topic"):
            channel = channel[: -len(" - Topic")].strip()
        suggested_title, suggested_artist, suggested_album = clean_artist_and_title(entry)

        items.append(
            {
                "index": idx,
                "id": vid or f"item_{idx}",
                "url": entry_url,
                "title": title,
                "channel": channel,
                "duration": dur or 0,
                "duration_text": format_duration(dur) if dur else "",
                "thumbnail": _pick_thumbnail(entry, vid),
                "suggested_title": suggested_title,
                "suggested_artist": suggested_artist,
                "suggested_album": suggested_album,
            }
        )

    if not items:
        raise RuntimeError("播放清單中沒有可下載的公開影片。")

    playlist_title = (info.get("title") or "YouTube 播放清單").strip()
    playlist_channel = (info.get("channel") or info.get("uploader") or "").strip()
    playlist_thumb = _pick_thumbnail(info) or (items[0]["thumbnail"] if items else "")

    return {
        "kind": "playlist",
        "id": info.get("id") or hints["list_id"] or "",
        "url": cleaned_url,
        "playlist_url": target_url,
        "title": playlist_title,
        "channel": playlist_channel,
        "thumbnail": playlist_thumb,
        "count": len(items),
        "skipped_count": skipped_count,
        "truncated": truncated,
        "max_items": max_limit,
        "total_duration": total_duration,
        "total_duration_text": format_duration(total_duration) if total_duration > 0 else "",
        "has_video_param": hints["has_video"],
        "is_mix": hints["is_mix"],
        "items": items,
        "audio_qualities": AUDIO_QUALITY_OPTIONS,
        "video_qualities": PLAYLIST_VIDEO_QUALITIES,
    }


def inspect_url(url: str, mode: str = "auto") -> dict[str, Any]:
    cleaned_url = validate_url(url)
    req_mode = (mode or "auto").strip().lower()
    if req_mode not in {"auto", "single", "playlist"}:
        req_mode = "auto"

    hints = parse_youtube_url_hints(cleaned_url)
    if req_mode == "playlist" or (req_mode == "auto" and hints["is_pure_playlist"]):
        return _inspect_playlist(cleaned_url, hints)

    opts = build_base_ydl_opts()
    opts["skip_download"] = True

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(cleaned_url, download=False)
    except Exception as exc:
        raise RuntimeError(friendly_error(exc)) from exc

    if not info:
        raise RuntimeError("無法讀取影片資訊，請確認網址是否正確。")

    # Fallback if extractor still returned a playlist container (e.g., channel/album URL without list= query)
    if info.get("_type") == "playlist" and info.get("entries"):
        if req_mode != "single":
            return _inspect_playlist(cleaned_url, hints)
        entries = [e for e in info["entries"] if e]
        if not entries:
            raise RuntimeError("找不到可下載的影片。")
        info = entries[0]

    suggested_title, suggested_artist, suggested_album = clean_artist_and_title(info)
    thumbnail = _pick_thumbnail(info, info.get("id") or "")

    return {
        "kind": "video",
        "id": info.get("id") or "",
        "url": info.get("webpage_url") or cleaned_url,
        "original_url": cleaned_url,
        "title": (info.get("title") or "未命名影片").strip(),
        "channel": (info.get("channel") or info.get("uploader") or "").strip(),
        "duration": info.get("duration") or 0,
        "duration_text": format_duration(info.get("duration")),
        "thumbnail": thumbnail,
        "view_count": info.get("view_count"),
        "upload_date": info.get("upload_date") or "",
        "upload_date_text": format_upload_date(info.get("upload_date")),
        "is_live": bool(info.get("is_live")),
        "suggested_title": suggested_title,
        "suggested_artist": suggested_artist,
        "suggested_album": suggested_album,
        "audio_qualities": AUDIO_QUALITY_OPTIONS,
        "video_qualities": extract_video_qualities(info),
        "has_playlist_param": hints["has_playlist"],
    }


def _convert_image_to_jpeg(src_path: Path, dst_path: Path) -> bool:
    ffmpeg_exe = find_ffmpeg_exe()
    if not ffmpeg_exe:
        return False
    cmd = [
        str(ffmpeg_exe),
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(src_path),
        "-vf",
        "scale='min(1000,iw)':'min(1000,ih)':force_original_aspect_ratio=decrease",
        "-q:v",
        "2",
        str(dst_path),
    ]
    res = subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
        timeout=30,
    )
    return res.returncode == 0 and dst_path.is_file() and dst_path.stat().st_size > 0


def _find_or_fetch_cover_jpg(temp_dir: Path, thumbnail_url: str) -> bytes | None:
    thumb_candidates = [
        p
        for p in temp_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".webp", ".png"}
    ]
    src_img: Path | None = thumb_candidates[0] if thumb_candidates else None

    if src_img is None and thumbnail_url:
        try:
            dl_path = temp_dir / "cover_raw.img"
            req = urllib.request.Request(
                thumbnail_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                dl_path.write_bytes(resp.read())
            src_img = dl_path
        except Exception:
            src_img = None

    if src_img is None:
        return None

    jpg_out = temp_dir / "cover_clean.jpg"
    if _convert_image_to_jpeg(src_img, jpg_out):
        return jpg_out.read_bytes()
    if src_img.suffix.lower() in {".jpg", ".jpeg"}:
        return src_img.read_bytes()
    return None


def apply_mp3_tags(
    mp3_path: Path,
    temp_dir: Path,
    embed_metadata: bool,
    embed_thumbnail: bool,
    meta_title: str,
    meta_artist: str,
    meta_album: str,
    upload_date: str,
    thumbnail_url: str,
) -> None:
    if not embed_metadata and not embed_thumbnail:
        return

    try:
        tags = ID3(str(mp3_path))
    except ID3NoHeaderError:
        tags = ID3()

    if embed_metadata:
        for frame in ("TIT2", "TPE1", "TALB", "TDRC", "TYER"):
            tags.delall(frame)
        if meta_title:
            tags.add(TIT2(encoding=3, text=[meta_title]))
        if meta_artist:
            tags.add(TPE1(encoding=3, text=[meta_artist]))
        if meta_album:
            tags.add(TALB(encoding=3, text=[meta_album]))
        if upload_date and len(upload_date) >= 4 and upload_date[:4].isdigit():
            tags.add(TDRC(encoding=3, text=[upload_date[:4]]))

    if embed_thumbnail:
        jpg_bytes = _find_or_fetch_cover_jpg(temp_dir, thumbnail_url)
        if jpg_bytes:
            tags.delall("APIC")
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/jpeg",
                    type=3,  # Front cover
                    desc="Cover",
                    data=jpg_bytes,
                )
            )

    # ID3v2.3 ensures Windows Explorer, Windows Media Player, phones & car stereos display cover + tags
    tags.save(str(mp3_path), v2_version=3)


class SettingsStore:
    # Stored in settings.json but never sent to the browser.
    PRIVATE_KEYS = {"phone_token"}

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.data = self._load()

    def _defaults(self) -> dict[str, Any]:
        if not DEFAULT_DOWNLOAD_DIR.is_dir():
            DEFAULT_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        return {
            "download_dir": str(DEFAULT_DOWNLOAD_DIR),
            "last_format": "mp3",
            "last_mp3_quality": "320",
            "last_mp4_quality": "1080",
            "embed_thumbnail": True,
            "embed_metadata": True,
            "playlist_subfolder": True,
            "playlist_skip_existing": True,
            "phone_enabled": False,
        }

    def _load(self) -> dict[str, Any]:
        defaults = self._defaults()
        if SETTINGS_FILE.is_file():
            try:
                loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    defaults.update(loaded)
            except Exception:
                pass
        # Ensure download dir exists or fall back safely
        dl_dir = Path(defaults["download_dir"])
        try:
            if not dl_dir.is_dir():
                dl_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            if not DEFAULT_DOWNLOAD_DIR.is_dir():
                DEFAULT_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
            defaults["download_dir"] = str(DEFAULT_DOWNLOAD_DIR)
        return defaults

    def get(self) -> dict[str, Any]:
        with self._lock:
            return {k: v for k, v in self.data.items() if k not in self.PRIVATE_KEYS}

    def _write(self) -> None:
        SETTINGS_FILE.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_phone_token(self, reset: bool = False) -> str:
        """Secret that a phone must present to use the app over Wi-Fi."""
        with self._lock:
            token = self.data.get("phone_token")
            if reset or not isinstance(token, str) or len(token) < 20:
                token = secrets.token_urlsafe(24)
                self.data["phone_token"] = token
                self._write()
            return token

    def set_phone_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.data["phone_enabled"] = bool(enabled)
            self._write()

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            allowed = {
                "download_dir",
                "last_format",
                "last_mp3_quality",
                "last_mp4_quality",
                "embed_thumbnail",
                "embed_metadata",
                "playlist_subfolder",
                "playlist_skip_existing",
            }
            for k, v in patch.items():
                if k in allowed:
                    if k == "download_dir":
                        p = Path(str(v)).expanduser()
                        p.mkdir(parents=True, exist_ok=True)
                        self.data[k] = str(p)
                    else:
                        self.data[k] = v
            self._write()
            return {k: v for k, v in self.data.items() if k not in self.PRIVATE_KEYS}


class DownloadManager:
    def __init__(self, settings: SettingsStore) -> None:
        self.settings = settings
        self.index = DownloadedIndex()
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._cancel_events: dict[str, threading.Event] = {}
        self._subscribers: list[queue.Queue[str]] = []
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ytdl")
        self._load_history()
        self._seed_index_from_tasks()

    def _seed_index_from_tasks(self) -> None:
        """Backfill DownloadedIndex from existing history.json items whose files still exist."""
        with self._lock:
            snapshot = list(self._tasks.values())
        batch: list[tuple[Path, str, str, Path]] = []
        for t in snapshot:
            if t.get("status") != "completed":
                continue
            fp_str = t.get("file_path") or ""
            if not fp_str:
                continue
            fp = Path(fp_str)
            if not fp.is_file():
                continue
            vid = extract_video_id(t.get("url") or "")
            fmt = (t.get("format") or fp.suffix.lstrip(".")).lower()
            if vid and fmt in {"mp3", "mp4"}:
                batch.append((fp.parent, fmt, vid, fp))
        self.index.record_many(batch)

    def _collect_existing_for_dir(self, output_dir: Path, fmt: str) -> tuple[dict[str, Path], dict[str, Path]]:
        existing_ids = self.index.get_existing_ids(output_dir, fmt)
        try:
            target_resolved = str(output_dir.resolve()).lower()
        except Exception:
            target_resolved = str(output_dir).lower()

        with self._lock:
            tasks_snap = list(self._tasks.values())
        for t in tasks_snap:
            if t.get("status") != "completed":
                continue
            if (t.get("format") or "").lower() != fmt.lower():
                continue
            fp_str = t.get("file_path") or ""
            if not fp_str:
                continue
            fp = Path(fp_str)
            if not fp.is_file():
                continue
            try:
                if str(fp.parent.resolve()).lower() != target_resolved:
                    continue
            except Exception:
                continue
            vid = extract_video_id(t.get("url") or "")
            if vid and vid not in existing_ids:
                existing_ids[vid] = fp

        existing_files = scan_folder_media_files(output_dir, fmt)
        return existing_ids, existing_files

    def annotate_playlist_existing(self, playlist: dict[str, Any]) -> dict[str, Any]:
        """Attach per-item already-downloaded flags for MP3/MP4 in root and subfolder."""
        cfg = self.settings.get()
        base_dir = Path(cfg["download_dir"])
        pl_title = (playlist.get("title") or "").strip()
        sub_dir = resolve_playlist_output_dir(base_dir, pl_title, create_subfolder=True)
        root_dir = base_dir.resolve()

        combos = {
            "mp3_sub": ("mp3", sub_dir),
            "mp3_root": ("mp3", root_dir),
            "mp4_sub": ("mp4", sub_dir),
            "mp4_root": ("mp4", root_dir),
        }
        lookups: dict[str, tuple[str, dict[str, Path], dict[str, Path]]] = {}
        for key, (fmt, d) in combos.items():
            ids_map, files_map = self._collect_existing_for_dir(d, fmt)
            lookups[key] = (fmt, ids_map, files_map)

        for item in playlist.get("items") or []:
            flags: dict[str, bool] = {}
            for key, (fmt, ids_map, files_map) in lookups.items():
                flags[key] = match_existing_file(item, fmt, ids_map, files_map) is not None
            item["existing"] = flags

        return playlist

    def _load_history(self) -> None:
        if not HISTORY_FILE.is_file():
            return
        try:
            items = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if not isinstance(items, list):
                return
            for item in items[:HISTORY_LIMIT]:
                tid = item.get("id")
                if not tid:
                    continue
                fp = item.get("file_path") or ""
                item["file_exists"] = bool(fp and Path(fp).is_file())
                self._tasks[tid] = item
                self._order.append(tid)
        except Exception:
            pass

    def _save_history(self) -> None:
        with self._lock:
            completed = [
                self._tasks[tid]
                for tid in self._order
                if self._tasks[tid].get("status") == "completed"
            ][:HISTORY_LIMIT]
        try:
            HISTORY_FILE.write_text(
                json.dumps(completed, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, event_type: str, payload: Any) -> None:
        msg = f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                except Exception:
                    pass

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._lock:
            result = []
            for tid in self._order:
                t = dict(self._tasks[tid])
                if t.get("status") == "completed":
                    fp = t.get("file_path") or ""
                    t["file_exists"] = bool(fp and Path(fp).is_file())
                result.append(t)
            return result

    def has_active_downloads(self) -> bool:
        with self._lock:
            return any(
                t.get("status") in {"queued", "downloading", "converting", "tagging"}
                for t in self._tasks.values()
            )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return dict(t) if t else None

    def start_download(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = validate_url(payload.get("url", ""))
        fmt = str(payload.get("format", "mp3")).lower()
        if fmt not in {"mp3", "mp4"}:
            raise ValueError("僅支援 MP3 或 MP4 格式。")

        quality = str(payload.get("quality") or ("320" if fmt == "mp3" else "1080"))
        if fmt == "mp3" and quality not in {"320", "256", "192", "128"}:
            quality = "320"
        elif fmt == "mp4" and quality != "best" and not quality.isdigit():
            quality = "1080"

        cfg = self.settings.get()
        output_dir = Path(payload.get("output_dir") or cfg["download_dir"])
        output_dir.mkdir(parents=True, exist_ok=True)

        # Persist user's last format/quality choices
        patch: dict[str, Any] = {
            "last_format": fmt,
            "embed_thumbnail": bool(payload.get("embed_thumbnail", True)),
            "embed_metadata": bool(payload.get("embed_metadata", True)),
        }
        if fmt == "mp3":
            patch["last_mp3_quality"] = quality
        else:
            patch["last_mp4_quality"] = quality
        self.settings.update(patch)

        task_id = uuid.uuid4().hex[:10]
        title = (payload.get("title") or "讀取中...").strip()
        meta_title = (payload.get("meta_title") or title).strip()
        meta_artist = (payload.get("meta_artist") or payload.get("channel") or "").strip()
        meta_album = (payload.get("meta_album") or "").strip()

        quality_badge = f"{quality} kbps" if fmt == "mp3" else ("最高畫質" if quality == "best" else f"{quality}p")

        task: dict[str, Any] = {
            "id": task_id,
            "url": url,
            "title": title,
            "channel": (payload.get("channel") or "").strip(),
            "thumbnail": (payload.get("thumbnail") or "").strip(),
            "duration_text": (payload.get("duration_text") or "").strip(),
            "upload_date": (payload.get("upload_date") or "").strip(),
            "format": fmt,
            "quality": quality,
            "quality_badge": quality_badge,
            "embed_thumbnail": bool(payload.get("embed_thumbnail", True)),
            "embed_metadata": bool(payload.get("embed_metadata", True)),
            "meta_title": meta_title,
            "meta_artist": meta_artist,
            "meta_album": meta_album,
            "auto_tags": bool(payload.get("auto_tags", False)),
            "fallback_album": (payload.get("fallback_album") or "").strip(),
            "playlist_title": (payload.get("playlist_title") or "").strip(),
            "output_dir": str(output_dir),
            "status": "queued",
            "status_text": "排隊等待下載...",
            "progress": 0.0,
            "speed_text": "",
            "eta_text": "",
            "size_text": "",
            "file_path": "",
            "file_name": "",
            "file_size_text": "",
            "file_exists": False,
            "error": "",
            "created_at": datetime.now().strftime("%Y/%m/%d %H:%M"),
        }

        cancel_event = threading.Event()
        with self._lock:
            self._tasks[task_id] = task
            self._order.insert(0, task_id)
            self._cancel_events[task_id] = cancel_event

        self._broadcast("task_update", dict(task))
        self._executor.submit(self._run_task, task_id, cancel_event)
        return dict(task)

    def start_batch_download(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("請至少選擇一首歌曲或影片。")
        if len(raw_items) > MAX_PLAYLIST_ITEMS:
            raise ValueError(f"單次批次最多支援 {MAX_PLAYLIST_ITEMS} 個項目。")

        fmt = str(payload.get("format", "mp3")).lower()
        if fmt not in {"mp3", "mp4"}:
            raise ValueError("僅支援 MP3 或 MP4 格式。")

        quality = str(payload.get("quality") or ("320" if fmt == "mp3" else "1080"))
        if fmt == "mp3" and quality not in {"320", "256", "192", "128"}:
            quality = "320"
        elif fmt == "mp4" and quality != "best" and not quality.isdigit():
            quality = "1080"

        embed_thumbnail = bool(payload.get("embed_thumbnail", True))
        embed_metadata = bool(payload.get("embed_metadata", True))
        create_subfolder = bool(payload.get("create_subfolder", True))
        skip_existing = bool(payload.get("skip_existing", True))
        playlist_title = (payload.get("playlist_title") or "").strip()

        cfg = self.settings.get()
        base_dir = Path(payload.get("output_dir") or cfg["download_dir"]).resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        output_dir = resolve_playlist_output_dir(base_dir, playlist_title, create_subfolder)
        output_dir.mkdir(parents=True, exist_ok=True)

        # Persist user's preferences
        patch: dict[str, Any] = {
            "last_format": fmt,
            "embed_thumbnail": embed_thumbnail,
            "embed_metadata": embed_metadata,
        }
        if not payload.get("_remote"):
            if "create_subfolder" in payload:
                patch["playlist_subfolder"] = create_subfolder
            if "skip_existing" in payload:
                patch["playlist_skip_existing"] = skip_existing
        if fmt == "mp3":
            patch["last_mp3_quality"] = quality
        else:
            patch["last_mp4_quality"] = quality
        self.settings.update(patch)

        existing_ids: dict[str, Path] = {}
        existing_files: dict[str, Path] = {}
        if skip_existing:
            existing_ids, existing_files = self._collect_existing_for_dir(output_dir, fmt)

        quality_badge = f"{quality} kbps" if fmt == "mp3" else ("最高畫質" if quality == "best" else f"{quality}p")
        now_str = datetime.now().strftime("%Y/%m/%d %H:%M")

        prepared: list[tuple[dict[str, Any], threading.Event]] = []
        skipped_existing = 0
        valid_count = 0

        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            raw_url = (entry.get("url") or "").strip()
            if not raw_url:
                continue
            url = validate_url(raw_url)
            valid_count += 1

            if skip_existing:
                matched = match_existing_file(entry, fmt, existing_ids, existing_files)
                if matched is not None:
                    vid = (entry.get("id") or "").strip() or extract_video_id(url)
                    if vid:
                        self.index.record(output_dir, fmt, vid, matched)
                    skipped_existing += 1
                    continue

            task_id = uuid.uuid4().hex[:10]
            title = (entry.get("title") or "讀取中...").strip()
            channel = (entry.get("channel") or "").strip()
            meta_title = (entry.get("meta_title") or entry.get("suggested_title") or title).strip()
            meta_artist = (entry.get("meta_artist") or entry.get("suggested_artist") or channel).strip()
            meta_album = (entry.get("meta_album") or entry.get("suggested_album") or "").strip()

            task: dict[str, Any] = {
                "id": task_id,
                "url": url,
                "title": title,
                "channel": channel,
                "thumbnail": (entry.get("thumbnail") or "").strip(),
                "duration_text": (entry.get("duration_text") or "").strip(),
                "upload_date": (entry.get("upload_date") or "").strip(),
                "format": fmt,
                "quality": quality,
                "quality_badge": quality_badge,
                "embed_thumbnail": embed_thumbnail,
                "embed_metadata": embed_metadata,
                "meta_title": meta_title,
                "meta_artist": meta_artist,
                "meta_album": meta_album,
                "auto_tags": True,
                "skip_existing": skip_existing,
                "fallback_album": playlist_title,
                "playlist_title": playlist_title,
                "output_dir": str(output_dir),
                "status": "queued",
                "status_text": "排隊等待下載...",
                "progress": 0.0,
                "speed_text": "",
                "eta_text": "",
                "size_text": "",
                "file_path": "",
                "file_name": "",
                "file_size_text": "",
                "file_exists": False,
                "error": "",
                "created_at": now_str,
            }
            prepared.append((task, threading.Event()))

        if valid_count == 0:
            raise ValueError("沒有可下載的有效項目。")

        if not prepared:
            return {"tasks": [], "skipped_existing": skipped_existing}

        # Keep playlist track order at the top of the queue (track 1 first)
        with self._lock:
            new_ids = []
            for task, ev in prepared:
                tid = task["id"]
                self._tasks[tid] = task
                self._cancel_events[tid] = ev
                new_ids.append(tid)
            self._order = new_ids + self._order

        self._broadcast("tasks_sync", self.list_tasks())

        for task, ev in prepared:
            self._executor.submit(self._run_task, task["id"], ev)

        return {
            "tasks": [dict(task) for task, _ in prepared],
            "skipped_existing": skipped_existing,
        }

    def cancel_all_tasks(self) -> int:
        count = 0
        with self._lock:
            for tid in self._order:
                task = self._tasks.get(tid)
                if not task:
                    continue
                if task["status"] in {"queued", "downloading", "converting", "tagging"}:
                    ev = self._cancel_events.get(tid)
                    if ev:
                        ev.set()
                    if task["status"] == "queued":
                        task["status"] = "cancelled"
                        task["status_text"] = "已取消"
                    else:
                        task["status_text"] = "正在取消..."
                    count += 1
        if count > 0:
            self._broadcast("tasks_sync", self.list_tasks())
        return count

    def cancel_task(self, task_id: str) -> bool:
        # _broadcast() takes self._lock itself, so it must run after the lock is released.
        snapshot: dict[str, Any] | None = None
        with self._lock:
            ev = self._cancel_events.get(task_id)
            task = self._tasks.get(task_id)
            if not task:
                return False
            if ev:
                ev.set()
            if task["status"] == "queued":
                task["status"] = "cancelled"
                task["status_text"] = "已取消"
                snapshot = dict(task)
            elif task["status"] in {"downloading", "converting", "tagging"}:
                task["status_text"] = "正在取消..."
                snapshot = dict(task)
        if snapshot is None:
            return False
        self._broadcast("task_update", snapshot)
        return True

    def remove_task(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False
            if task["status"] in {"queued", "downloading", "converting", "tagging"}:
                ev = self._cancel_events.get(task_id)
                if ev:
                    ev.set()
            self._tasks.pop(task_id, None)
            self._cancel_events.pop(task_id, None)
            if task_id in self._order:
                self._order.remove(task_id)
        self._save_history()
        self._broadcast("task_removed", {"id": task_id})
        return True

    def clear_finished(self) -> None:
        with self._lock:
            removable = [
                tid
                for tid in self._order
                if self._tasks[tid]["status"] in {"completed", "cancelled", "error"}
            ]
            for tid in removable:
                self._tasks.pop(tid, None)
                self._cancel_events.pop(tid, None)
                self._order.remove(tid)
        self._save_history()
        self._broadcast("tasks_sync", self.list_tasks())

    def _update_task(self, task_id: str, **fields: Any) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return
            task.update(fields)
            snapshot = dict(task)
        self._broadcast("task_update", snapshot)

    def _run_task(self, task_id: str, cancel_event: threading.Event) -> None:
        task = self.get_task(task_id)
        if not task or cancel_event.is_set():
            self._update_task(task_id, status="cancelled", status_text="已取消")
            return

        if not find_ffmpeg_exe():
            self._update_task(
                task_id,
                status="error",
                status_text="下載失敗",
                error="找不到 FFmpeg (bin/ffmpeg.exe)，無法進行 MP3/MP4 轉檔合併。",
            )
            return

        output_dir = Path(task["output_dir"])
        output_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = output_dir / f".ytdl_tmp_{task_id}"
        temp_dir.mkdir(parents=True, exist_ok=True)

        fmt = task["format"]
        quality = task["quality"]
        last_emit = [0.0]
        stream_phase = [0]

        def progress_hook(d: dict[str, Any]) -> None:
            if cancel_event.is_set():
                raise DownloadCancelled("User cancelled")

            st = d.get("status")
            if st == "downloading":
                now = time.monotonic()
                if now - last_emit[0] < 0.12:
                    return
                last_emit[0] = now

                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                pct = (downloaded / total * 100.0) if total > 0 else 0.0
                pct = max(0.0, min(99.9, pct))

                speed = d.get("speed")
                speed_text = f"{format_bytes(speed)}/s" if speed else ""
                eta = d.get("eta")
                eta_text = format_duration(eta) if eta is not None else ""
                size_text = (
                    f"{format_bytes(downloaded)} / {format_bytes(total)}"
                    if total > 0
                    else format_bytes(downloaded)
                )

                if fmt == "mp4":
                    info_dict = d.get("info_dict") or {}
                    acodec = info_dict.get("acodec")
                    vcodec = info_dict.get("vcodec")
                    if vcodec not in (None, "none") and acodec in (None, "none"):
                        stage_label = "正在下載視訊軌..."
                    elif acodec not in (None, "none") and vcodec in (None, "none"):
                        stage_label = "正在下載音訊軌..."
                    else:
                        stage_label = "正在下載影片..."
                else:
                    stage_label = "正在下載音訊..."

                self._update_task(
                    task_id,
                    status="downloading",
                    status_text=stage_label,
                    progress=round(pct, 1),
                    speed_text=speed_text,
                    eta_text=eta_text,
                    size_text=size_text,
                )
            elif st == "finished":
                stream_phase[0] += 1
                if fmt == "mp3":
                    self._update_task(
                        task_id,
                        status="converting",
                        status_text=f"正在轉換為 {quality} kbps MP3...",
                        progress=100.0,
                        speed_text="",
                        eta_text="",
                    )
                else:
                    label = "正在合併高畫質 MP4..." if stream_phase[0] >= 2 else "正在準備音訊軌與合併..."
                    self._update_task(
                        task_id,
                        status="converting",
                        status_text=label,
                        progress=100.0,
                        speed_text="",
                        eta_text="",
                    )

        def postprocessor_hook(d: dict[str, Any]) -> None:
            if cancel_event.is_set():
                raise DownloadCancelled("User cancelled")
            if d.get("status") == "started":
                pp = d.get("postprocessor") or ""
                if "ExtractAudio" in pp:
                    self._update_task(
                        task_id,
                        status="converting",
                        status_text=f"正在轉換為 {quality} kbps MP3...",
                        progress=100.0,
                    )
                elif "Merger" in pp:
                    self._update_task(
                        task_id,
                        status="converting",
                        status_text="正在封裝合併為 MP4...",
                        progress=100.0,
                    )

        try:
            self._update_task(
                task_id,
                status="downloading",
                status_text="正在連線 YouTube...",
                progress=0.0,
            )

            ydl_opts = build_base_ydl_opts()
            ydl_opts.update(
                {
                    "outtmpl": str(temp_dir / "media.%(ext)s"),
                    "progress_hooks": [progress_hook],
                    "postprocessor_hooks": [postprocessor_hook],
                    "overwrites": True,
                }
            )

            if fmt == "mp3":
                ydl_opts["format"] = "bestaudio/best"
                ydl_opts["writethumbnail"] = bool(task["embed_thumbnail"])
                ydl_opts["postprocessors"] = [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": quality,
                    }
                ]
            else:
                if quality == "best":
                    ydl_opts["format"] = (
                        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                        "bestvideo+bestaudio/best"
                    )
                else:
                    h = int(quality)
                    if h <= 1080:
                        # Prefer H.264 (avc1) + AAC (m4a) for universal Windows/mobile playback
                        ydl_opts["format"] = (
                            f"bestvideo[height<={h}][vcodec^=avc1]+bestaudio[ext=m4a]/"
                            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                            f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
                        )
                    else:
                        ydl_opts["format"] = (
                            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
                            f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
                        )
                ydl_opts["merge_output_format"] = "mp4"

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(task["url"], download=True)

            if cancel_event.is_set():
                raise DownloadCancelled("User cancelled")

            # Refresh title/metadata from full extracted info (especially valuable for playlist tracks)
            if info:
                actual_title = (info.get("title") or task["title"]).strip()
                actual_channel = (info.get("channel") or info.get("uploader") or task["channel"]).strip()
                actual_thumb = _pick_thumbnail(info, info.get("id") or "") or task["thumbnail"]
                suggested_title, suggested_artist, suggested_album = clean_artist_and_title(info)
                auto_tags = bool(task.get("auto_tags"))

                if task["title"] in {"", "讀取中..."} or auto_tags:
                    task["title"] = actual_title
                    self._update_task(
                        task_id,
                        title=actual_title,
                        channel=actual_channel,
                        thumbnail=actual_thumb,
                        duration_text=format_duration(info.get("duration")) if info.get("duration") else task["duration_text"],
                    )
                if auto_tags:
                    task["meta_title"] = suggested_title or actual_title
                    task["meta_artist"] = suggested_artist or actual_channel
                    task["meta_album"] = suggested_album or task.get("fallback_album") or task["meta_album"]
                else:
                    if not task["meta_title"] or task["meta_title"] == "讀取中...":
                        task["meta_title"] = suggested_title
                    if not task["meta_artist"]:
                        task["meta_artist"] = suggested_artist
                    if not task["meta_album"]:
                        task["meta_album"] = suggested_album or task.get("fallback_album") or ""
                if not task["upload_date"]:
                    task["upload_date"] = info.get("upload_date") or ""
                if actual_thumb:
                    task["thumbnail"] = actual_thumb

            # Locate output media file inside temp_dir
            produced = temp_dir / f"media.{fmt}"
            if not produced.is_file():
                matches = [p for p in temp_dir.glob(f"*.{fmt}") if p.is_file()]
                if not matches:
                    matches = [
                        p
                        for p in temp_dir.iterdir()
                        if p.is_file() and p.suffix.lower() not in {".jpg", ".jpeg", ".webp", ".png", ".part"}
                    ]
                if not matches:
                    raise RuntimeError("轉檔完成但找不到輸出檔案。")
                produced = matches[0]

            if fmt == "mp3" and (task["embed_metadata"] or task["embed_thumbnail"]):
                self._update_task(
                    task_id,
                    status="tagging",
                    status_text="正在嵌入封面縮圖與 ID3 歌曲標籤...",
                    progress=100.0,
                )
                apply_mp3_tags(
                    mp3_path=produced,
                    temp_dir=temp_dir,
                    embed_metadata=bool(task["embed_metadata"]),
                    embed_thumbnail=bool(task["embed_thumbnail"]),
                    meta_title=task["meta_title"] or task["title"],
                    meta_artist=task["meta_artist"],
                    meta_album=task["meta_album"],
                    upload_date=task["upload_date"],
                    thumbnail_url=task["thumbnail"],
                )

            if cancel_event.is_set():
                raise DownloadCancelled("User cancelled")

            # Choose clean user-facing filename
            desired_stem = task["meta_title"] if (fmt == "mp3" and task["meta_title"]) else task["title"]
            final_ext = produced.suffix.lstrip(".") or fmt
            safe_stem = sanitize_filename(desired_stem)
            direct_target = output_dir / f"{safe_stem}.{final_ext}"
            vid = (info.get("id") if isinstance(info, dict) else "") or extract_video_id(task["url"])

            if task.get("skip_existing") and direct_target.is_file():
                final_path = direct_target
                status_text = "已存在（自動略過重複）"
            else:
                final_path = get_unique_path(output_dir, safe_stem, final_ext)
                shutil.move(str(produced), str(final_path))
                status_text = "下載完成"

            if vid:
                self.index.record(output_dir, fmt, vid, final_path)

            file_size = final_path.stat().st_size
            self._update_task(
                task_id,
                status="completed",
                status_text=status_text,
                progress=100.0,
                speed_text="",
                eta_text="",
                size_text=format_bytes(file_size),
                file_path=str(final_path),
                file_name=final_path.name,
                file_size_text=format_bytes(file_size),
                file_exists=True,
                error="",
            )
            self._save_history()

        except DownloadCancelled:
            self._update_task(
                task_id,
                status="cancelled",
                status_text="已取消",
                speed_text="",
                eta_text="",
            )
        except Exception as exc:
            self._update_task(
                task_id,
                status="error",
                status_text="下載失敗",
                speed_text="",
                eta_text="",
                error=friendly_error(exc),
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            with self._lock:
                self._cancel_events.pop(task_id, None)
