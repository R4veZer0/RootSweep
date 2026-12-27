import os
import sys
import ssl
import json
import ctypes
import certifi
import urllib.request
import tempfile
import subprocess
import webbrowser
import threading
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs


def create_github_ssl_context() -> ssl.SSLContext:
    """
    Creates an explicit SSL context using certifi's bundled CA store
    (`ssl.create_default_context(cafile=certifi.where())`) so HTTPS requests
    to api.github.com and github.com never fail with CERTIFICATE_VERIFY_FAILED
    on fresh Windows client machines.
    """
    ssl_context = ssl.create_default_context(cafile=certifi.where())
    try:
        ssl_context.load_default_certs()
    except Exception:
        pass
    return ssl_context


def enable_high_dpi_awareness():
    """
    Enables Per-Monitor V2 High-DPI awareness on Windows so 4K text, icons,
    and native dialogs render crisp without OS bitmap scaling.
    """
    if sys.platform != "win32":
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


enable_high_dpi_awareness()

from version import (
    APP_NAME,
    APP_VERSION,
    GITHUB_REPO,
    GITHUB_RELEASES_API,
    GITHUB_RELEASES_PAGE,
)
from scanner import (
    CDriveScanner,
    send_to_recycle_bin,
    open_in_explorer,
    format_bytes,
    inspect_directory_children,
    relocate_folder_with_junction,
    get_relocate_presets,
    pick_folder_dialog,
    open_recycle_bin,
    empty_recycle_bin,
    get_recycle_bin_status,
    SCAN_PROGRESS,
)
from lock_detector import get_locking_processes, terminate_locking_processes
from junction_ledger import list_active_junctions, restore_junction

def get_base_dir() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


STATIC_DIR = os.path.join(get_base_dir(), "static")


class CleanerRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def log_message(self, format, *args):
        pass

    def _send_json(self, status_code: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError, OSError):
            pass

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/progress":
            self._send_json(200, {"ok": True, "progress": SCAN_PROGRESS})
            return

        if parsed.path == "/api/scan":
            qs = parse_qs(parsed.query)
            min_mb = float(qs.get("min_mb", ["15"])[0])
            dormant_days = int(qs.get("dormant_days", ["60"])[0])
            try:
                scanner = CDriveScanner(min_size_mb=min_mb, dormant_days=dormant_days)
                data = scanner.run_full_scan()
                data["app_version"] = APP_VERSION
                self._send_json(200, {"ok": True, "data": data})
            except Exception as e:
                self._send_json(500, {"ok": False, "error": str(e)})
            return

        if parsed.path == "/api/drive":
            scanner = CDriveScanner()
            self._send_json(200, {"ok": True, "drive": scanner.get_drive_overview("C:\\")})
            return

        if parsed.path == "/api/junctions":
            self._send_json(200, {"ok": True, "junctions": list_active_junctions()})
            return

        if parsed.path == "/api/media":
            qs = parse_qs(parsed.query)
            file_path = qs.get("path", [""])[0]
            if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
                self._send_json(404, {"ok": False, "error": "Media file not found"})
                return
            ext = os.path.splitext(file_path)[1].lower()
            mime_map = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
                ".bmp": "image/bmp",
                ".mp4": "video/mp4",
                ".webm": "video/webm",
                ".mov": "video/quicktime",
                ".mkv": "video/x-matroska",
            }
            content_type = mime_map.get(ext, "application/octet-stream")
            try:
                fsize = os.path.getsize(file_path)
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(fsize))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                with open(file_path, "rb") as mf:
                    while True:
                        chunk = mf.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (ConnectionAbortedError, BrokenPipeError, OSError):
                pass
            return

        if parsed.path == "/api/check-update":
            try:
                ssl_context = create_github_ssl_context()
                req = urllib.request.Request(
                    GITHUB_RELEASES_API,
                    headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                )
                with urllib.request.urlopen(req, timeout=8, context=ssl_context) as resp:
                    releases = json.loads(resp.read().decode("utf-8"))

                # Support both standard Releases and Beta Pre-Releases!
                rel = releases[0] if isinstance(releases, list) and len(releases) > 0 else (releases if isinstance(releases, dict) else {})
                tag = str(rel.get("tag_name", "")).lstrip("vV").strip()
                html_url = rel.get("html_url", GITHUB_RELEASES_PAGE)
                download_url = ""
                for asset in rel.get("assets", []):
                    aname = str(asset.get("name", "")).lower()
                    if aname.endswith(".exe"):
                        download_url = asset.get("browser_download_url", "")
                        break

                def parse_ver(v_str: str):
                    clean = str(v_str or "").strip().lstrip("vV")
                    if "-" in clean:
                        core, pre = clean.split("-", 1)
                        is_stable = 0
                    else:
                        core, pre = clean, ""
                        is_stable = 1
                    nums = [int(x) for x in core.split(".") if x.isdigit()]
                    while len(nums) < 3:
                        nums.append(0)
                    return (tuple(nums), is_stable, pre.lower())

                has_update = False
                if tag:
                    try:
                        has_update = parse_ver(tag) > parse_ver(APP_VERSION)
                    except Exception:
                        has_update = False

                self._send_json(200, {
                    "ok": True,
                    "current_version": APP_VERSION,
                    "latest_version": tag or APP_VERSION,
                    "has_update": has_update,
                    "download_url": download_url,
                    "release_url": html_url,
                })
            except Exception as e:
                self._send_json(200, {
                    "ok": False,
                    "current_version": APP_VERSION,
                    "error": f"Could not reach GitHub Releases ({e})",
                    "release_url": GITHUB_RELEASES_PAGE,
                })
            return

        if parsed.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        content_length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            body = json.loads(raw_body)
        except json.JSONDecodeError:
            self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
            return

        if parsed.path == "/api/locks":
            target_path = body.get("path", "")
            locks = get_locking_processes(target_path)
            self._send_json(200, {"ok": True, "path": target_path, "processes": locks})
            return

        if parsed.path == "/api/kill-locks":
            pids = body.get("pids", [])
            ok, msg = terminate_locking_processes(pids)
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            return

        if parsed.path == "/api/junctions/restore":
            source_path = body.get("source_path", "")
            ok, msg = restore_junction(source_path)
            self._send_json(200 if ok else 400, {
                "ok": ok,
                "message": msg,
                "junctions": list_active_junctions(),
            })
            return

        if parsed.path == "/api/reveal":
            target_path = body.get("path", "")
            ok, msg = open_in_explorer(target_path)
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            return

        if parsed.path == "/api/inspect":
            target_path = body.get("path", "")
            res = inspect_directory_children(target_path, limit=30)
            self._send_json(200 if res.get("ok") else 400, res)
            return

        if parsed.path == "/api/relocate-presets":
            source_path = body.get("path", "")
            res = get_relocate_presets(source_path)
            self._send_json(200, res)
            return

        if parsed.path == "/api/pick-folder":
            initial_dir = body.get("initial_dir", "D:\\")
            ok, chosen_path = pick_folder_dialog(initial_dir)
            self._send_json(200, {"ok": ok, "path": chosen_path})
            return

        if parsed.path == "/api/relocate":
            source_path = body.get("path", "")
            dest_drive = body.get("dest_drive", "D:\\")
            custom_target_dir = body.get("target_dir", "").strip()
            dest_root = os.path.join(dest_drive, "C_Drive_Relocated")
            ok, msg, reclaimed = relocate_folder_with_junction(
                source_path, dest_root=dest_root, exact_target_dir=custom_target_dir
            )
            self._send_json(200 if ok else 400, {
                "ok": ok,
                "message": msg,
                "reclaimed_bytes": reclaimed,
                "reclaimed_fmt": format_bytes(reclaimed),
            })
            return

        if parsed.path == "/api/relocate-batch":
            paths = body.get("paths", [])
            dest_root = body.get("dest_root", "D:\\C_Drive_Relocated").strip() or "D:\\C_Drive_Relocated"
            if not isinstance(paths, list) or not paths:
                self._send_json(400, {"ok": False, "message": "No folders provided for batch offload."})
                return

            succeeded = []
            failed = []
            total_reclaimed = 0
            for src in paths:
                leaf = os.path.basename(src.rstrip("\\/"))
                target_full = os.path.join(dest_root, leaf)
                ok, msg, reclaimed = relocate_folder_with_junction(
                    src, dest_root=dest_root, exact_target_dir=target_full
                )
                if ok:
                    succeeded.append({"path": src, "target": target_full, "message": msg, "reclaimed_bytes": reclaimed})
                    total_reclaimed += reclaimed
                else:
                    failed.append({"path": src, "error": msg})

            self._send_json(200, {
                "ok": len(succeeded) > 0,
                "succeeded": succeeded,
                "failed": failed,
                "reclaimed_bytes": total_reclaimed,
                "reclaimed_fmt": format_bytes(total_reclaimed),
                "message": f"Offloaded {len(succeeded)} folder(s) to {dest_root} via Directory Junction!",
            })
            return

        if parsed.path == "/api/install-update":
            download_url = body.get("download_url", "").strip()
            if not download_url:
                webbrowser.open(GITHUB_RELEASES_PAGE)
                self._send_json(200, {"ok": True, "message": "Opened GitHub Releases page in browser."})
                return
            try:
                ssl_context = create_github_ssl_context()
                temp_setup = os.path.join(tempfile.gettempdir(), f"{APP_NAME}_Setup_Update.exe")
                req = urllib.request.Request(
                    download_url,
                    headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                )
                with urllib.request.urlopen(req, timeout=60, context=ssl_context) as resp, open(temp_setup, "wb") as out_f:
                    out_f.write(resp.read())
                subprocess.Popen([temp_setup])
                self._send_json(200, {"ok": True, "message": "Downloaded update! Launching Setup wizard..."})
                threading.Timer(1.2, lambda: os._exit(0)).start()
            except Exception as e:
                self._send_json(400, {"ok": False, "error": f"Update download failed: {e}"})
            return

        if parsed.path == "/api/recycle-bin/open":
            ok, msg = open_recycle_bin()
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg})
            return

        if parsed.path == "/api/recycle-bin/empty":
            ok, msg = empty_recycle_bin()
            rb = get_recycle_bin_status()
            self._send_json(200 if ok else 400, {"ok": ok, "message": msg, "recycle_bin": rb})
            return

        if parsed.path == "/api/recycle":
            paths = body.get("paths", [])
            if not isinstance(paths, list) or not paths:
                self._send_json(400, {"ok": False, "error": "No paths provided for Recycle Bin."})
                return

            succeeded = []
            failed = []
            reclaimed_bytes = 0

            for p in paths:
                fallback_size = body.get("sizes", {}).get(p, 0)
                ok, msg, actual_reclaimed = send_to_recycle_bin(p)
                if ok:
                    used_sz = actual_reclaimed if actual_reclaimed > 0 else fallback_size
                    succeeded.append({"path": p, "message": msg, "reclaimed_bytes": used_sz})
                    reclaimed_bytes += used_sz
                else:
                    failed.append({"path": p, "error": msg})

            self._send_json(200, {
                "ok": True,
                "succeeded": succeeded,
                "failed": failed,
                "reclaimed_bytes": reclaimed_bytes,
                "reclaimed_fmt": format_bytes(reclaimed_bytes),
            })
            return

        self._send_json(404, {"ok": False, "error": "Unknown API endpoint"})


def run_server(port: int = 8765, open_browser: bool = True):
    server_address = ("127.0.0.1", port)
    httpd = ThreadingHTTPServer(server_address, CleanerRequestHandler)
    url = f"http://127.0.0.1:{port}"
    print("=" * 64)
    print(f"  C: Drive Space Recovery & Leftover Hunter Prototype v2")
    print(f"  Dashboard URL: {url}")
    print(f"  Features     : Inspector | D: Drive Junction Relocator | Recycle Bin")
    print("=" * 64)
    print("Press Ctrl+C to stop the server.")

    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        httpd.server_close()


def find_free_port(preferred: int = 8765) -> int:
    import socket
    for p in [preferred, 8766, 8767, 8768, 0]:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", p))
                return s.getsockname()[1]
        except OSError:
            continue
    return preferred


def run_desktop_app():
    """
    Launches RootSweep inside its own dedicated native Windows desktop window (via pywebview),
    with a background local server thread. Falls back to browser only if --browser is passed.
    """
    port = find_free_port(8765)
    server_address = ("127.0.0.1", port)
    httpd = ThreadingHTTPServer(server_address, CleanerRequestHandler)
    url = f"http://127.0.0.1:{port}"

    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()

    try:
        import webview
        window = webview.create_window(
            title=f"{APP_NAME} (v{APP_VERSION}) — C: Drive Space Recovery & Leftover Hunter",
            url=url,
            width=1540,
            height=920,
            min_size=(1060, 680),
            background_color="#0b0f19",
            text_select=True,
        )
        webview.start()
        httpd.shutdown()
        return
    except Exception as e:
        print(f"Native window fallback to browser ({e})")
        run_server(port=port, open_browser=True)


if __name__ == "__main__":
    if "--browser" in sys.argv or "--no-browser" in sys.argv:
        no_browser = "--no-browser" in sys.argv
        port_arg = 8765
        for arg in sys.argv[1:]:
            if arg.startswith("--port="):
                port_arg = int(arg.split("=")[1])
        run_server(port=port_arg, open_browser=not no_browser)
    else:
        run_desktop_app()
