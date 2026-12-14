from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import mimetypes
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

import yt_dlp

from downloader import (
    BASE_DIR,
    CREATE_NO_WINDOW,
    DownloadManager,
    SettingsStore,
    find_ffmpeg_exe,
    find_node_path,
    inspect_url,
)

STATIC_DIR = BASE_DIR / "static"
APP_PROFILE_DIR = BASE_DIR / ".app_profile"

# Phone (Wi-Fi) access
PHONE_PORTS = list(range(8765, 8775))  # stable port so a phone bookmark keeps working
AUTH_COOKIE = "ytdl_phone"
AUTH_COOKIE_MAX_AGE = 400 * 24 * 3600
# Endpoints that act on the PC itself (dialogs, Explorer, pip); never reachable from a phone.
DESKTOP_ONLY_PATHS = {
    "/api/choose-folder",
    "/api/open-folder",
    "/api/open-file",
    "/api/update-ytdlp",
    "/api/phone",
}
MEDIA_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}

PAIRING_REQUIRED_HTML = """<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>需要配對</title>
<style>
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#0b0d12;color:#f3f5f9;font-family:system-ui,-apple-system,"PingFang TC","Noto Sans TC",sans-serif;padding:24px;box-sizing:border-box}
.box{max-width:360px;text-align:center;line-height:1.6}
h1{font-size:20px;margin:0 0 8px}p{color:#9ba4b8;font-size:15px;margin:0}
</style></head><body><div class="box">
<h1>請先用手機掃描 QR code</h1>
<p>在電腦上的「YT 音樂下載器」點右上角的手機圖示，開啟「允許手機連線」，再用手機相機掃描畫面上的 QR code。</p>
</div></body></html>"""


def get_lan_ip() -> str | None:
    """Best guess at this PC's address on the local Wi-Fi/LAN."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            # UDP connect sends no packets; it only picks the outgoing interface.
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return None


def make_qr_svg(data: str) -> str:
    try:
        import segno
    except ImportError:
        return ""
    try:
        return segno.make(data, error="m").svg_inline(scale=5, border=2, dark="#000000", light="#ffffff")
    except Exception:
        return ""


class AppContext:
    def __init__(self) -> None:
        self.settings = SettingsStore()
        self.manager = DownloadManager(self.settings)
        self.sse_lock = threading.Lock()
        self.sse_clients = 0
        self.had_client = False
        self.last_disconnect_at = 0.0
        self.dialog_lock = threading.Lock()
        self.shutdown_event = threading.Event()
        self.browser_proc: subprocess.Popen[Any] | None = None
        self.handler_cls: type[BaseHTTPRequestHandler] | None = None
        self.phone_lock = threading.Lock()
        self.phone_server: ThreadingHTTPServer | None = None
        self.phone_error = ""

    # ---- Phone (Wi-Fi) access ----
    def start_phone_server(self) -> None:
        with self.phone_lock:
            if self.phone_server is not None or self.handler_cls is None:
                return
            server: ThreadingHTTPServer | None = None
            for port in PHONE_PORTS + [0]:
                try:
                    server = PhoneHTTPServer(("0.0.0.0", port), self.handler_cls)
                    break
                except OSError:
                    continue
            if server is None:
                self.phone_error = "無法開啟手機連線用的連接埠。"
                return
            self.phone_error = ""
            threading.Thread(target=server.serve_forever, daemon=True, name="phone-http").start()
            self.phone_server = server

    def stop_phone_server(self) -> None:
        with self.phone_lock:
            server = self.phone_server
            self.phone_server = None
        if server is not None:
            server.stopped = True  # ends open event streams from phones
            server.shutdown()
            server.server_close()

    def phone_info(self) -> dict[str, Any]:
        settings = self.settings.get()
        with self.phone_lock:
            server = self.phone_server
        info: dict[str, Any] = {
            "enabled": bool(settings.get("phone_enabled")),
            "running": server is not None,
            "url": "",
            "address": "",
            "qr_svg": "",
            "error": self.phone_error,
        }
        if server is None:
            return info
        ip = get_lan_ip()
        if not ip:
            info["error"] = "找不到這台電腦的區域網路位址，請確認電腦已連上 Wi-Fi 或網路線。"
            return info
        port = server.server_address[1]
        token = self.settings.get_phone_token()
        pair_url = f"http://{ip}:{port}/pair?t={quote(token)}"
        info.update(
            {
                "url": pair_url,
                "address": f"http://{ip}:{port}",
                "qr_svg": make_qr_svg(pair_url),
            }
        )
        return info

    def register_sse_client(self) -> None:
        with self.sse_lock:
            self.sse_clients += 1
            self.had_client = True
            self.last_disconnect_at = 0.0

    def unregister_sse_client(self) -> None:
        with self.sse_lock:
            self.sse_clients = max(0, self.sse_clients - 1)
            if self.sse_clients == 0:
                self.last_disconnect_at = time.monotonic()

    def env_status(self) -> dict[str, Any]:
        return {
            "ffmpeg": find_ffmpeg_exe() is not None,
            "node": find_node_path() is not None,
            "ytdlp_version": yt_dlp.version.__version__,
        }

    def is_allowed_file(self, candidate: Path) -> bool:
        try:
            resolved = candidate.resolve()
        except Exception:
            return False
        if not resolved.is_file():
            return False
        # Must belong to either a tracked task or current download folder
        dl_dir = Path(self.settings.get()["download_dir"]).resolve()
        if resolved.parent == dl_dir or dl_dir in resolved.parents:
            return True
        for task in self.manager.list_tasks():
            fp = task.get("file_path")
            if fp:
                try:
                    if Path(fp).resolve() == resolved:
                        return True
                except Exception:
                    pass
        return False


def choose_folder_dialog(initial_dir: str) -> str | None:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    root.update()
    selected = filedialog.askdirectory(
        parent=root,
        title="選擇音樂／影片儲存資料夾",
        initialdir=initial_dir if Path(initial_dir).is_dir() else str(BASE_DIR),
        mustexist=True,
    )
    root.destroy()
    return selected or None


def make_handler(ctx: AppContext):
    class RequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress noisy stdout access logs in desktop mode
            if os.environ.get("YTDL_DEBUG"):
                super().log_message(format, *args)

        @property
        def is_remote(self) -> bool:
            """True for requests arriving on the Wi-Fi (phone) server."""
            return bool(getattr(self.server, "is_phone", False))

        def _host_ok(self, host: str) -> bool:
            port = self.server.server_address[1]
            if not self.is_remote:
                return host in {f"127.0.0.1:{port}", f"localhost:{port}"}
            # Phones reach us by IP address. Rejecting host names blocks DNS rebinding.
            name, sep, host_port = host.rpartition(":")
            if not sep or host_port != str(port):
                return False
            try:
                ipaddress.IPv4Address(name)
            except ValueError:
                return False
            return True

        def _phone_authorized(self) -> bool:
            raw = self.headers.get("Cookie") or ""
            try:
                morsel = SimpleCookie(raw).get(AUTH_COOKIE)
            except CookieError:
                return False
            if morsel is None or not morsel.value:
                return False
            token = ctx.settings.get_phone_token()
            return hmac.compare_digest(morsel.value.encode(), token.encode())

        def _check_request(self, state_changing: bool) -> bool:
            """Only accept requests from this app's own page.

            Any website open in the user's browser can send requests to a local
            server. Checking Host blocks DNS rebinding; for state-changing
            requests, checking Origin and requiring a JSON Content-Type (which
            forces a CORS preflight that we never answer) blocks cross-site
            requests. Phone requests must also carry the pairing cookie.
            """
            host = (self.headers.get("Host") or "").strip().lower()
            if not self._host_ok(host):
                self._send_json({"error": "Forbidden"}, status=HTTPStatus.FORBIDDEN)
                return False
            if state_changing:
                origin = (self.headers.get("Origin") or "").strip().lower()
                if origin and origin != f"http://{host}":
                    self._send_json({"error": "Forbidden"}, status=HTTPStatus.FORBIDDEN)
                    return False
                ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._send_json({"error": "Unsupported Media Type"}, status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                    return False
            if self.is_remote:
                path = urlparse(self.path).path
                if path == "/pair" or path.startswith("/static/") or path == "/favicon.ico":
                    return True
                if not self._phone_authorized():
                    if path in {"/", "/index.html"}:
                        self._send_html(PAIRING_REQUIRED_HTML, status=HTTPStatus.UNAUTHORIZED)
                    else:
                        self._send_json(
                            {"ok": False, "error": "手機尚未配對，請重新掃描電腦上的 QR code。"},
                            status=HTTPStatus.UNAUTHORIZED,
                        )
                    return False
                if path in DESKTOP_ONLY_PATHS:
                    self._send_json(
                        {"ok": False, "error": "這個功能只能在電腦上使用。"},
                        status=HTTPStatus.FORBIDDEN,
                    )
                    return False
            return True

        def _send_html(self, html: str, status: int = HTTPStatus.OK) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _handle_pair(self, query: str) -> None:
            supplied = (parse_qs(query).get("t") or [""])[0]
            token = ctx.settings.get_phone_token()
            if not supplied or not hmac.compare_digest(supplied.encode(), token.encode()):
                self._send_html(PAIRING_REQUIRED_HTML, status=HTTPStatus.UNAUTHORIZED)
                return
            cookie = (
                f"{AUTH_COOKIE}={token}; Path=/; Max-Age={AUTH_COOKIE_MAX_AGE}; "
                "HttpOnly; SameSite=Strict"
            )
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Set-Cookie", cookie)
            # Drop the token from the address bar and history.
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def _send_task_file(self, task_id: str) -> None:
            task = ctx.manager.get_task(task_id)
            if not task or task.get("status") != "completed":
                self._send_json({"ok": False, "error": "找不到這個下載項目。"}, status=HTTPStatus.NOT_FOUND)
                return
            file_path = Path(task.get("file_path") or "")
            if not task.get("file_path") or not file_path.is_file():
                self._send_json(
                    {"ok": False, "error": "電腦上的檔案已被移動或刪除。"},
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            size = file_path.stat().st_size
            ext = file_path.suffix.lower()
            ascii_name = "".join(
                ch for ch in file_path.name if 32 <= ord(ch) < 127 and ch not in '"\\'
            ).strip()
            if not ascii_name or ascii_name == ext or ascii_name.startswith("."):
                ascii_name = f"download{ext}"
            disposition = (
                f"attachment; filename=\"{ascii_name}\"; "
                f"filename*=UTF-8''{quote(file_path.name, safe='')}"
            )
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", MEDIA_TYPES.get(ext, "application/octet-stream"))
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", disposition)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                with open(file_path, "rb") as fh:
                    shutil.copyfileobj(fh, self.wfile, 256 * 1024)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True

        def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 10_000_000))
            if not raw:
                return {}
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def _serve_file(self, file_path: Path) -> None:
            try:
                resolved = file_path.resolve()
                static_root = STATIC_DIR.resolve()
                if resolved != static_root and static_root not in resolved.parents:
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                if not resolved.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                content = resolved.read_bytes()
                mime, _ = mimetypes.guess_type(str(resolved))
                if not mime:
                    mime = "application/octet-stream"
                if mime.startswith("text/") or mime in {
                    "application/javascript",
                    "application/json",
                    "image/svg+xml",
                }:
                    mime = f"{mime}; charset=utf-8"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(content)
            except Exception:
                self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            q = ctx.manager.subscribe()
            ctx.register_sse_client()
            try:
                init_payload = json.dumps(ctx.manager.list_tasks(), ensure_ascii=False)
                self.wfile.write(f"event: init\ndata: {init_payload}\n\n".encode("utf-8"))
                self.wfile.flush()

                while not ctx.shutdown_event.is_set():
                    # Phone streams end when phone access is turned off or re-paired.
                    if self.is_remote and (
                        getattr(self.server, "stopped", False) or not self._phone_authorized()
                    ):
                        break
                    try:
                        msg = q.get(timeout=10.0)
                        self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                ctx.manager.unsubscribe(q)
                ctx.unregister_sse_client()

        def do_GET(self) -> None:
            if not self._check_request(state_changing=False):
                return
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path == "/" or path == "/index.html":
                self._serve_file(STATIC_DIR / "index.html")
                return
            if path.startswith("/static/"):
                rel = path[len("/static/") :]
                self._serve_file(STATIC_DIR / rel)
                return
            if path == "/favicon.ico":
                self._serve_file(STATIC_DIR / "icon.svg")
                return
            if path == "/api/health":
                self._send_json({"ok": True, **ctx.env_status()})
                return
            if path == "/api/state":
                self._send_json(
                    {
                        "settings": ctx.settings.get(),
                        "tasks": ctx.manager.list_tasks(),
                        "status": ctx.env_status(),
                        "client": {"remote": self.is_remote},
                    }
                )
                return
            if path == "/api/events":
                self._handle_sse()
                return
            if path == "/pair" and self.is_remote:
                self._handle_pair(parsed.query)
                return
            if path == "/api/phone":
                self._send_json({"ok": True, "phone": ctx.phone_info()})
                return
            if path.startswith("/api/tasks/") and path.endswith("/file"):
                task_id = path[len("/api/tasks/") : -len("/file")].strip("/")
                self._send_task_file(task_id)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            if not self._check_request(state_changing=True):
                return
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            try:
                body = self._read_json()
            except Exception:
                self._send_json({"error": "無效的請求格式"}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/inspect":
                url = body.get("url", "")
                mode = body.get("mode", "auto")
                try:
                    info = inspect_url(url, mode=mode)
                    if info.get("kind") == "playlist":
                        ctx.manager.annotate_playlist_existing(info)
                        self._send_json({"ok": True, "kind": "playlist", "playlist": info})
                    else:
                        self._send_json({"ok": True, "kind": "video", "video": info})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return

            if self.is_remote:
                # A phone may not choose where files are written on the PC.
                body.pop("output_dir", None)
                body.pop("download_dir", None)
                body["create_subfolder"] = False
                body["_remote"] = True

            if path == "/api/phone":
                try:
                    if body.get("reset_token"):
                        ctx.settings.get_phone_token(reset=True)
                    if "enabled" in body:
                        enabled = bool(body.get("enabled"))
                        ctx.settings.set_phone_enabled(enabled)
                        if enabled:
                            ctx.start_phone_server()
                        else:
                            ctx.stop_phone_server()
                    self._send_json({"ok": True, "phone": ctx.phone_info()})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/download":
                try:
                    task = ctx.manager.start_download(body)
                    self._send_json({"ok": True, "task": task})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/download-batch":
                try:
                    result = ctx.manager.start_batch_download(body)
                    tasks = result["tasks"]
                    self._send_json(
                        {
                            "ok": True,
                            "tasks": tasks,
                            "count": len(tasks),
                            "skipped_existing": result["skipped_existing"],
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/tasks/cancel-all":
                cancelled = ctx.manager.cancel_all_tasks()
                self._send_json({"ok": True, "cancelled": cancelled})
                return

            if path.startswith("/api/tasks/") and path.endswith("/cancel"):
                task_id = path[len("/api/tasks/") : -len("/cancel")].strip("/")
                ok = ctx.manager.cancel_task(task_id)
                self._send_json({"ok": ok})
                return

            if path == "/api/tasks/clear":
                ctx.manager.clear_finished()
                self._send_json({"ok": True})
                return

            if path == "/api/settings":
                try:
                    updated = ctx.settings.update(body)
                    self._send_json({"ok": True, "settings": updated})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/choose-folder":
                if not ctx.dialog_lock.acquire(blocking=False):
                    self._send_json({"ok": False, "busy": True})
                    return
                try:
                    current = ctx.settings.get()["download_dir"]
                    chosen = choose_folder_dialog(current)
                    if chosen:
                        updated = ctx.settings.update({"download_dir": chosen})
                        self._send_json({"ok": True, "changed": True, "settings": updated})
                    else:
                        self._send_json({"ok": True, "changed": False, "settings": ctx.settings.get()})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                finally:
                    ctx.dialog_lock.release()
                return

            if path == "/api/open-folder":
                target = Path(ctx.settings.get()["download_dir"])
                target.mkdir(parents=True, exist_ok=True)
                try:
                    if sys.platform == "win32":
                        os.startfile(str(target))  # type: ignore[attr-defined]
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/open-file":
                raw_path = body.get("path", "")
                reveal = bool(body.get("reveal", True))
                file_path = Path(raw_path)
                if not ctx.is_allowed_file(file_path):
                    self._send_json(
                        {"ok": False, "error": "找不到該檔案，可能已被移動或刪除。"},
                        status=HTTPStatus.NOT_FOUND,
                    )
                    return
                try:
                    if sys.platform == "win32":
                        if reveal:
                            subprocess.Popen(["explorer.exe", "/select,", str(file_path.resolve())])
                        else:
                            os.startfile(str(file_path.resolve()))  # type: ignore[attr-defined]
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/update-ytdlp":
                try:
                    py_exe = Path(sys.executable)
                    console_py = py_exe.with_name("python.exe")
                    runner = str(console_py if console_py.is_file() else py_exe)
                    proc = subprocess.run(
                        [runner, "-m", "pip", "install", "-U", "yt-dlp"],
                        capture_output=True,
                        text=True,
                        creationflags=CREATE_NO_WINDOW,
                        timeout=120,
                    )
                    if proc.returncode == 0:
                        self._send_json(
                            {
                                "ok": True,
                                "message": "已檢查並更新 yt-dlp，重新啟動軟體後生效。",
                            }
                        )
                    else:
                        self._send_json(
                            {
                                "ok": False,
                                "error": (proc.stderr or proc.stdout or "更新失敗")[-240:],
                            },
                            status=HTTPStatus.INTERNAL_SERVER_ERROR,
                        )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:
            if not self._check_request(state_changing=True):
                return
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            if path.startswith("/api/tasks/"):
                task_id = path[len("/api/tasks/") :].strip("/")
                ok = ctx.manager.remove_task(task_id)
                self._send_json({"ok": ok})
                return
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    return RequestHandler


def find_app_browser() -> Path | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("LocalAppData", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
    ]
    for p in candidates:
        if p.is_file():
            return p
    for name in ("msedge", "chrome"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def launch_desktop_window(url: str) -> subprocess.Popen[Any] | None:
    browser = find_app_browser()
    if browser:
        APP_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(browser),
            f"--app={url}",
            f"--user-data-dir={APP_PROFILE_DIR}",
            "--window-size=1100,780",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-sync",
        ]
        try:
            return subprocess.Popen(cmd)
        except Exception:
            pass
    webbrowser.open(url)
    return None


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class PhoneHTTPServer(ThreadingHTTPServer):
    """Listens on all interfaces so phones on the same Wi-Fi can connect."""

    daemon_threads = True
    # On Windows SO_REUSEADDR lets two processes share a port; fail instead and try the next one.
    allow_reuse_address = False
    is_phone = True
    stopped = False


def start_lifecycle_watchdog(server: ThreadingHTTPServer, ctx: AppContext) -> None:
    def watch() -> None:
        started_at = time.monotonic()
        while not ctx.shutdown_event.is_set():
            time.sleep(1.5)
            now = time.monotonic()
            proc_exited = ctx.browser_proc is not None and ctx.browser_proc.poll() is not None
            with ctx.sse_lock:
                clients = ctx.sse_clients
                had_client = ctx.had_client
                last_disc = ctx.last_disconnect_at

            if ctx.manager.has_active_downloads():
                continue

            if proc_exited and clients == 0 and (had_client or now - started_at > 10):
                ctx.shutdown_event.set()
                threading.Thread(target=server.shutdown, daemon=True).start()
                return

            if had_client and clients == 0 and last_disc > 0 and (now - last_disc) >= 6.0:
                ctx.shutdown_event.set()
                threading.Thread(target=server.shutdown, daemon=True).start()
                return

    threading.Thread(target=watch, daemon=True).start()


def main() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    parser = argparse.ArgumentParser(description="YouTube 音樂與影片下載器")
    parser.add_argument("--port", type=int, default=0, help="指定本機伺服器埠號 (預設自動)")
    parser.add_argument("--no-browser", action="store_true", help="只啟動後端伺服器，不自動開啟視窗")
    args = parser.parse_args()

    ctx = AppContext()
    ctx.handler_cls = make_handler(ctx)
    server = QuietThreadingHTTPServer(("127.0.0.1", args.port), ctx.handler_cls)
    if ctx.settings.get().get("phone_enabled"):
        ctx.start_phone_server()
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"

    if args.no_browser:
        print(f"YT Music Downloader server running at {url}", flush=True)
    else:
        ctx.browser_proc = launch_desktop_window(url)
        start_lifecycle_watchdog(server, ctx)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ctx.shutdown_event.set()
        ctx.stop_phone_server()
        server.server_close()


if __name__ == "__main__":
    main()
