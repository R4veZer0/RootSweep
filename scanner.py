import os
import sys
import time
import ctypes
from ctypes import wintypes
import shutil
import winreg
import hashlib
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Dict, Any, Set, Tuple

from lock_detector import get_locking_processes, terminate_locking_processes
from junction_ledger import record_junction, list_active_junctions, restore_junction

# Windows API constants for Recycle Bin (SHFileOperationW & SHEmptyRecycleBinW)
FO_DELETE = 3
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_NOERRORUI = 0x0400
FOF_SILENT = 0x0004

SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESSUI = 0x00000002
SHERB_NOSOUND = 0x00000004


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_longlong),
        ("i64NumItems", ctypes.c_longlong),
    ]


def format_bytes(size: int) -> str:
    """Formats byte size into human-readable string."""
    if size <= 0:
        return "0 B"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024.0:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} PB"


# Windows File Attribute masks for Cloud / OneDrive placeholders & Reparse Points
FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_PINNED = 0x00080000
FILE_ATTRIBUTE_UNPINNED = 0x00100000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000

CLOUD_PLACEHOLDER_MASK = (
    FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
    | FILE_ATTRIBUTE_UNPINNED
)


def is_cloud_or_reparse_attrs(st_file_attributes: int) -> bool:
    """
    Returns True if a file/folder's Win32 attributes indicate it is a symlink, junction,
    or a OneDrive / iCloud / Dropbox Files-On-Demand cloud placeholder that would hang if opened!
    """
    return bool(st_file_attributes & (FILE_ATTRIBUTE_REPARSE_POINT | CLOUD_PLACEHOLDER_MASK))


def is_reparse_point(path: str) -> bool:
    """Checks if a path is a symlink or Windows directory junction (FILE_ATTRIBUTE_REPARSE_POINT)."""
    try:
        st = os.lstat(path)
        return is_cloud_or_reparse_attrs(st.st_file_attributes)
    except Exception:
        return False


SAVE_EXACT_FILENAMES = {
    "prefs.prop",
    "sync.dat",
    "savedata.bin",
    "metadata.9.json",
}

SAVE_FILE_EXTENSIONS = {
    ".sav",
    ".save",
    ".slot",
    ".sl2",
    ".sl3",
    ".co2",
    ".asav",
    ".srm",
    ".savestate",
    ".mcd",
    ".mcr",
    ".gci",
    ".ps2",
    ".ess",
    ".skse",
    ".fos",
    ".lsx",
    ".savegame",
}

SAVE_FILENAME_SUFFIXES = (
    ".dlog",
    ".save.bak",
    ".sav.bak",
)

SAVE_FILENAME_PREFIXES = (
    "save_",
    "savedata",
    "savegame",
)

SAVE_FOLDER_PATH_TOKENS = (
    "telltale games",
    "saved games",
    "savegames",
    "savedata",
    "saves",
    "\\remote\\",
)

SAVE_FOLDER_KEYWORDS = (
    "telltale games",
    "saved games",
    "savegames",
    "savedata",
    "savegame",
    "saves",
    "remote",
    "profiles",
)


def _is_save_file_name(name_low: str) -> bool:
    """Checks if a lowercase filename matches exact save filenames, extensions, or patterns."""
    if name_low in SAVE_EXACT_FILENAMES:
        return True
    if name_low.endswith(SAVE_FILENAME_SUFFIXES) or name_low.startswith(SAVE_FILENAME_PREFIXES):
        return True
    _, ext = os.path.splitext(name_low)
    if ext in SAVE_FILE_EXTENSIONS:
        return True
    # Match *.state* (e.g. game.state, game.state0, game.state1, game.state.auto)
    if ext.startswith(".state") or ".state" in name_low:
        return True
    return False


def detect_save_game_signatures(dir_path: str, max_depth: int = 2) -> Dict[str, Any]:
    """
    Expanded Save-Game Heuristic (Telltale, Modern Engines & Emulators):
    Inspects candidate directories shallowly (max_depth <= 2) for game save signatures:
    - Exact filenames: 'prefs.prop', 'sync.dat', 'savedata.bin', 'metadata.9.json'
    - Extensions: *.asav (Unreal Engine), *.sl3, *.co2 (FromSoftware),
      *.srm, *.state*, *.savestate, *.mcd, *.mcr, *.gci, *.ps2 (Emulators), *.sav, *.save, *.slot
    - Filename patterns: *.dlog, *.save.bak, *.sav.bak, save_*, savedata*, savegame*
    - Folder path tokens: 'telltale games', 'saved games', 'savegames', 'savedata', 'saves', '\\remote\\'
    Returns {"has_saves": bool, "count": int, "samples": List[str]}
    """
    max_depth = min(max_depth, 2)
    samples: List[str] = []
    budget = [600]

    norm_root = os.path.normpath(dir_path).lower()
    norm_root_check = norm_root + "\\"
    for tok in SAVE_FOLDER_PATH_TOKENS:
        if tok in norm_root_check:
            clean_tok = tok.strip("\\")
            samples.append(f"[{clean_tok}]")
            break

    def walk_check(cur_path: str, depth: int):
        if depth > max_depth or budget[0] <= 0 or len(samples) >= 5:
            return
        try:
            with os.scandir(cur_path) as it:
                for entry in it:
                    if budget[0] <= 0 or len(samples) >= 5:
                        break
                    budget[0] -= 1
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if is_cloud_or_reparse_attrs(st.st_file_attributes):
                            continue
                        name_low = entry.name.lower()
                        if entry.is_file(follow_symlinks=False):
                            if _is_save_file_name(name_low):
                                samples.append(entry.name)
                        elif entry.is_dir(follow_symlinks=False):
                            entry_path_low = (os.path.normpath(entry.path).lower()) + "\\"
                            if any(tok in entry_path_low for tok in SAVE_FOLDER_PATH_TOKENS) or any(
                                kw == name_low or kw in name_low for kw in SAVE_FOLDER_KEYWORDS
                            ):
                                samples.append(f"{entry.name}\\")
                            if depth < max_depth:
                                walk_check(entry.path, depth + 1)
                    except (FileNotFoundError, PermissionError, OSError):
                        continue
        except (FileNotFoundError, PermissionError, OSError):
            pass

    walk_check(dir_path, 0)
    return {
        "has_saves": len(samples) > 0,
        "count": len(samples),
        "samples": samples[:3],
    }


def get_recycle_bin_status() -> Dict[str, Any]:
    """Queries the size and item count of the Windows Recycle Bin on C:."""
    info = SHQUERYRBINFO(ctypes.sizeof(SHQUERYRBINFO), 0, 0)
    res = ctypes.windll.shell32.SHQueryRecycleBinW("C:\\", ctypes.byref(info))
    if res == 0:
        return {
            "size_bytes": max(0, int(info.i64Size)),
            "size_fmt": format_bytes(max(0, int(info.i64Size))),
            "item_count": max(0, int(info.i64NumItems)),
        }
    # Fallback: try querying all drives (None)
    res2 = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    if res2 == 0:
        return {
            "size_bytes": max(0, int(info.i64Size)),
            "size_fmt": format_bytes(max(0, int(info.i64Size))),
            "item_count": max(0, int(info.i64NumItems)),
        }
    return {"size_bytes": 0, "size_fmt": "0 B", "item_count": 0}


def open_recycle_bin() -> Tuple[bool, str]:
    """Opens the Windows Recycle Bin special folder in File Explorer."""
    try:
        ctypes.windll.shell32.ShellExecuteW(
            None, "open", "explorer.exe", "shell:RecycleBinFolder", None, 1
        )
        return True, "Opened Windows Recycle Bin."
    except Exception as e:
        return False, str(e)


def empty_recycle_bin() -> Tuple[bool, str]:
    """Empties the Windows Recycle Bin."""
    try:
        res = ctypes.windll.shell32.SHEmptyRecycleBinW(
            None, None, SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
        )
        if res == 0 or res == -2147418113:  # -2147418113 = already empty
            return True, "Recycle Bin emptied!"
        return False, f"Could not empty Recycle Bin (Code {res})."
    except Exception as e:
        return False, str(e)


def _sh_recycle_single(abs_path: str) -> Tuple[bool, int]:
    """Low-level call to SHFileOperationW for a single path."""
    p_from = abs_path + "\0\0"
    file_op = SHFILEOPSTRUCTW(
        hwnd=None,
        wFunc=FO_DELETE,
        pFrom=p_from,
        pTo=None,
        fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT,
        fAnyOperationsAborted=False,
        hNameMappings=None,
        lpszProgressTitle=None,
    )
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(file_op))
    ok = (res == 0 and not file_op.fAnyOperationsAborted and not os.path.exists(abs_path))
    return ok, res


def _get_item_size_fast(path: str) -> int:
    try:
        if os.path.isfile(path):
            return os.path.getsize(path)
        sz, _, _ = get_dir_stats(path, max_depth=3)
        return sz
    except OSError:
        return 0


def send_to_recycle_bin(target_path: str) -> Tuple[bool, str, int]:
    """
    Safely sends a file or directory to the Windows Recycle Bin.
    If a directory is a shared cache/temp folder where 1-2 files are locked by a running
    background process, it automatically falls back to recycling all unlocked child files
    & subfolders inside it so the user still reclaims all unlocked space!
    """
    abs_path = os.path.normpath(os.path.abspath(target_path))
    if not os.path.exists(abs_path):
        return False, f"Path does not exist: {abs_path}", 0

    protected_roots = {
        os.path.normpath("C:\\"),
        os.path.normpath("C:\\Windows"),
        os.path.normpath("C:\\Windows\\System32"),
        os.path.normpath("C:\\Program Files"),
        os.path.normpath("C:\\Program Files (x86)"),
        os.path.normpath("C:\\ProgramData"),
        os.path.normpath("C:\\Users"),
        os.path.normpath(os.path.expanduser("~")),
        os.path.normpath(os.path.expanduser("~\\AppData")),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local")),
        os.path.normpath(os.path.expanduser("~\\AppData\\Roaming")),
        os.path.normpath(os.path.expanduser("~\\AppData\\LocalLow")),
    }
    if abs_path.rstrip("\\").lower() in {p.rstrip("\\").lower() for p in protected_roots}:
        return False, f"Protected system root cannot be deleted: {abs_path}", 0

    shared_cache_containers = {
        os.path.normpath(os.path.expanduser("~\\AppData\\Local\\Temp")).lower(),
        os.path.normpath("C:\\Windows\\Temp").lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local\\Microsoft\\Windows\\Explorer")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local\\NVIDIA\\DXCache")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local\\NVIDIA\\GLCache")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local\\AMD\\DxCache")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local\\D3DSCache")).lower(),
        os.path.normpath("C:\\Windows\\SoftwareDistribution\\Download").lower(),
    }

    is_dir = os.path.isdir(abs_path)
    initial_size = _get_item_size_fast(abs_path)

    if not is_dir or abs_path.lower() not in shared_cache_containers:
        ok, code = _sh_recycle_single(abs_path)
        if ok:
            return True, "Moved to Recycle Bin.", initial_size
        if not is_dir:
            return False, f"File is currently locked by a running program (Code {code}).", 0

    reclaimed_bytes = 0
    deleted_count = 0
    locked_count = 0

    def clean_dir_contents(dir_path: str, depth: int = 0):
        nonlocal reclaimed_bytes, deleted_count, locked_count
        try:
            with os.scandir(dir_path) as it:
                entries = list(it)
        except (PermissionError, OSError):
            locked_count += 1
            return

        for entry in entries:
            try:
                child_path = os.path.normpath(entry.path)
                if abs_path.lower().endswith("microsoft\\windows\\explorer"):
                    fname_low = entry.name.lower()
                    if not (fname_low.startswith("thumbcache_") or fname_low.startswith("iconcache_")):
                        continue

                child_size = _get_item_size_fast(child_path)
                ok_child, _ = _sh_recycle_single(child_path)
                if ok_child:
                    reclaimed_bytes += child_size
                    deleted_count += 1
                else:
                    if entry.is_dir(follow_symlinks=False) and depth < 2:
                        clean_dir_contents(child_path, depth + 1)
                    else:
                        locked_count += 1
            except (PermissionError, OSError):
                locked_count += 1

    clean_dir_contents(abs_path, depth=0)

    if deleted_count > 0:
        msg = f"Cleaned {deleted_count} unlocked items ({format_bytes(reclaimed_bytes)})"
        if locked_count > 0:
            msg += f"; {locked_count} active in-use files skipped."
        return True, msg, reclaimed_bytes

    return False, f"All {locked_count} files inside are actively locked by a running process or require Admin rights.", 0


def open_in_explorer(target_path: str) -> Tuple[bool, str]:
    """Opens Windows File Explorer and highlights the file/folder."""
    abs_path = os.path.abspath(target_path)
    if not os.path.exists(abs_path):
        return False, "Path does not exist."
    try:
        ctypes.windll.shell32.ShellExecuteW(
            None, "open", "explorer.exe", f'/select,"{abs_path}"', None, 1
        )
        return True, "Opened in File Explorer."
    except Exception as e:
        return False, str(e)


def inspect_directory_children(target_path: str, limit: int = 25) -> Dict[str, Any]:
    """
    Drill-down folder & file inspector for the 380px Right-Hand Inspector Drawer:
    - Returns top immediate subfolders and files inside target_path sorted by size descending
    - Detects previewable media files (images/videos) inside the target or if target itself is media
    - Builds a dependency / path hierarchy breadcrumb trail
    - Queries Windows Restart Manager (`rstrtmgr.dll`) for any active locking processes
    - Checks for save-game signatures
    """
    abs_path = os.path.normpath(os.path.abspath(target_path))
    if not os.path.exists(abs_path):
        return {"ok": False, "error": "Path does not exist."}

    image_exts = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
    video_exts = {".mp4", ".webm", ".mov", ".mkv"}

    # Build path hierarchy chain (e.g. C:\ -> Users -> User -> AppData -> Roaming -> Vortex)
    parts = [p for p in abs_path.split("\\") if p]
    hierarchy = []
    accum = ""
    for idx, part in enumerate(parts):
        accum = part + "\\" if idx == 0 else os.path.join(accum, part)
        hierarchy.append({"name": part, "path": accum})

    locks = get_locking_processes(abs_path, max_files=48)

    if os.path.isfile(abs_path):
        st = os.stat(abs_path)
        ext = os.path.splitext(abs_path)[1].lower()
        media_type = "image" if ext in image_exts else ("video" if ext in video_exts else None)
        return {
            "ok": True,
            "parent_path": abs_path,
            "is_dir": False,
            "size_bytes": st.st_size,
            "size_fmt": format_bytes(st.st_size),
            "last_modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "hierarchy": hierarchy,
            "media_preview": {"type": media_type, "path": abs_path, "name": os.path.basename(abs_path)}
            if media_type
            else None,
            "save_info": {"has_saves": False, "samples": []},
            "locks": locks,
            "total_children": 0,
            "children": [],
        }

    children = []
    media_preview = None
    now = time.time()
    try:
        with os.scandir(abs_path) as it:
            for entry in it:
                try:
                    if is_reparse_point(entry.path):
                        continue
                    c_path = os.path.normpath(entry.path)
                    if entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        sz = st.st_size
                        mtime = st.st_mtime
                        fcount = 1
                        kind = "file"
                        ext = os.path.splitext(entry.name)[1].lower()
                        if media_preview is None and sz <= 250 * 1024 * 1024:
                            if ext in image_exts:
                                media_preview = {"type": "image", "path": c_path, "name": entry.name}
                            elif ext in video_exts:
                                media_preview = {"type": "video", "path": c_path, "name": entry.name}
                    elif entry.is_dir(follow_symlinks=False):
                        sz, mtime, fcount = get_dir_stats(c_path, max_depth=3)
                        kind = "dir"
                    else:
                        continue

                    if sz <= 0:
                        continue
                    days_old = max(0, int((now - mtime) / 86400))
                    children.append({
                        "name": entry.name,
                        "path": c_path,
                        "kind": kind,
                        "size_bytes": sz,
                        "size_fmt": format_bytes(sz),
                        "file_count": fcount,
                        "days_inactive": days_old,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(mtime)),
                    })
                except (PermissionError, OSError):
                    continue
    except (PermissionError, OSError) as e:
        return {"ok": False, "error": str(e)}

    children.sort(key=lambda x: x["size_bytes"], reverse=True)
    save_info = detect_save_game_signatures(abs_path, max_depth=2)
    return {
        "ok": True,
        "parent_path": abs_path,
        "is_dir": True,
        "hierarchy": hierarchy,
        "media_preview": media_preview,
        "save_info": save_info,
        "locks": locks,
        "total_children": len(children),
        "children": children[:limit],
    }


def get_available_target_drives() -> List[Dict[str, Any]]:
    """
    Returns mounted NTFS drives (excluding C:) that have write permissions
    where folders can be relocated via Directory Junction.
    """
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if bitmask & (1 << i):
            letter = chr(ord("A") + i)
            root = f"{letter}:\\"
            if letter == "C":
                continue
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(root)
            # DRIVE_FIXED = 3, DRIVE_REMOVABLE = 2
            if drive_type in (2, 3):
                try:
                    vol_name_buf = ctypes.create_unicode_buffer(261)
                    fs_name_buf = ctypes.create_unicode_buffer(261)
                    serial_num = ctypes.c_ulong(0)
                    max_comp_len = ctypes.c_ulong(0)
                    fs_flags = ctypes.c_ulong(0)

                    vol_ok = ctypes.windll.kernel32.GetVolumeInformationW(
                        ctypes.c_wchar_p(root),
                        vol_name_buf,
                        ctypes.sizeof(vol_name_buf),
                        ctypes.byref(serial_num),
                        ctypes.byref(max_comp_len),
                        ctypes.byref(fs_flags),
                        fs_name_buf,
                        ctypes.sizeof(fs_name_buf),
                    )
                    fs_name = fs_name_buf.value.upper() if vol_ok else "NTFS"
                    vol_label = vol_name_buf.value.strip() if vol_ok else ""
                    if not vol_label:
                        vol_label = "Target Disk"

                    # Filter for NTFS drives with write permissions
                    if fs_name and fs_name != "NTFS":
                        continue
                    if not os.access(root, os.W_OK):
                        continue

                    usage = shutil.disk_usage(root)
                    used_pct = round((usage.used / usage.total) * 100, 1) if usage.total > 0 else 0.0
                    drives.append({
                        "letter": f"{letter}:",
                        "drive": root,
                        "label": vol_label,
                        "filesystem": fs_name or "NTFS",
                        "writable": True,
                        "online": True,
                        "total_bytes": usage.total,
                        "used_bytes": usage.used,
                        "free_bytes": usage.free,
                        "used_percent": used_pct,
                        "used_fmt": format_bytes(usage.used),
                        "free_fmt": format_bytes(usage.free),
                        "total_fmt": format_bytes(usage.total),
                    })
                except (FileNotFoundError, PermissionError, OSError, Exception):
                    continue
    return drives


def get_relocate_presets(source_dir: str) -> Dict[str, Any]:
    """
    Generates smart destination path suggestions on other drives (D:\\, E:\\, etc.)
    based on the source C: path:
    - Detects existing SteamLibrary\\steamapps\\common, Vortex Mods, Epic Games, Program Files on target drives
    - Offers Mirror Structure (e.g. D:\\steamapps\\common\\<Game>)
    - Offers Standard Relocated Folder (D:\\C_Drive_Relocated\\<Folder>)
    """
    src_abs = os.path.normpath(os.path.abspath(source_dir))
    src_low = src_abs.lower()
    folder_name = os.path.basename(src_abs)
    drives = get_available_target_drives()
    suggestions = []

    for d in drives:
        drv = d["drive"]  # e.g. "D:\\"
        drv_label = f"{drv} ({d['free_fmt']} Free)"

        # 1. If source is inside steamapps\common\<Game>
        if "steamapps\\common\\" in src_low:
            existing_steam_lib = os.path.join(drv, "SteamLibrary", "steamapps", "common")
            if os.path.exists(os.path.join(drv, "SteamLibrary")):
                suggestions.append({
                    "label": f"Existing Steam Library on {drv} ({existing_steam_lib}\\{folder_name})",
                    "target_parent": existing_steam_lib,
                    "target_full": os.path.join(existing_steam_lib, folder_name),
                    "drive": drv,
                })
            direct_steamapps = os.path.join(drv, "steamapps", "common")
            suggestions.append({
                "label": f"Steamapps Folder on {drv} ({direct_steamapps}\\{folder_name})",
                "target_parent": direct_steamapps,
                "target_full": os.path.join(direct_steamapps, folder_name),
                "drive": drv,
            })

        # 2. If source is Vortex (or Vortex\downloads)
        if "vortex" in src_low:
            vortex_mods_dir = os.path.join(drv, "Vortex Mods")
            suggestions.append({
                "label": f"Vortex Mods Folder on {drv} ({vortex_mods_dir}\\{folder_name})",
                "target_parent": vortex_mods_dir,
                "target_full": os.path.join(vortex_mods_dir, folder_name),
                "drive": drv,
            })

        # 3. Mirror original C: subpath on target drive (e.g. C:\ProgramData\BlueStacks_nxt -> D:\ProgramData\BlueStacks_nxt)
        rel_from_c = src_abs[3:] if len(src_abs) > 3 and src_abs[1:3] == ":\\" else folder_name
        mirrored_full = os.path.join(drv, rel_from_c)
        mirrored_parent = os.path.dirname(mirrored_full)
        suggestions.append({
            "label": f"Mirror C: Folder Structure on {drv} ({mirrored_full})",
            "target_parent": mirrored_parent,
            "target_full": mirrored_full,
            "drive": drv,
        })

        # 4. Clean organized folder D:\C_Drive_Relocated\<Folder>
        reloc_root = os.path.join(drv, "C_Drive_Relocated")
        suggestions.append({
            "label": f"Relocated Storage Folder on {drv} ({reloc_root}\\{folder_name})",
            "target_parent": reloc_root,
            "target_full": os.path.join(reloc_root, folder_name),
            "drive": drv,
        })

    return {
        "ok": True,
        "source_path": src_abs,
        "folder_name": folder_name,
        "drives": drives,
        "suggestions": suggestions,
    }


def pick_folder_dialog(initial_dir: str = "D:\\") -> Tuple[bool, str]:
    """
    Opens a native Windows Folder Picker dialog so the user can choose any custom folder on D: (or another drive).
    """
    ps_script = f"""
    Add-Type -AssemblyName System.Windows.Forms
    $f = New-Object System.Windows.Forms.FolderBrowserDialog
    $f.Description = 'Select destination folder on D: (or another drive) to move this folder into'
    $f.SelectedPath = '{initial_dir}'
    $f.ShowNewFolderButton = $true
    if ($f.ShowDialog() -eq 'OK') {{
        Write-Output $f.SelectedPath
    }}
    """
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Sta", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
        )
        chosen = (proc.stdout or "").strip()
        if chosen:
            return True, os.path.normpath(chosen)
        return False, "Folder selection cancelled."
    except Exception as e:
        return False, str(e)


def relocate_folder_with_junction(
    source_dir: str,
    dest_root: str = "D:\\C_Drive_Relocated",
    exact_target_dir: str = "",
) -> Tuple[bool, str, int]:
    """
    Moves a large folder from C: to any chosen destination path on another drive
    (e.g., D:\\SteamLibrary\\steamapps\\common\\<Game>, D:\\steamapps\\<Folder>, or a custom path)
    and creates a transparent Windows Directory Junction (mklink /J) at the original C: path.
    Apps continue working seamlessly as if the files were still on C:, while freeing 100% of the C: space!
    """
    src_abs = os.path.normpath(os.path.abspath(source_dir))
    if not os.path.exists(src_abs) or not os.path.isdir(src_abs):
        return False, "Only existing directories can be relocated with a junction.", 0
    if is_reparse_point(src_abs):
        return False, "This folder is already a symlink or directory junction!", 0

    protected = {
        os.path.normpath("C:\\").lower(),
        os.path.normpath("C:\\Windows").lower(),
        os.path.normpath("C:\\Program Files").lower(),
        os.path.normpath("C:\\Program Files (x86)").lower(),
        os.path.normpath("C:\\ProgramData").lower(),
        os.path.normpath("C:\\Users").lower(),
        os.path.normpath(os.path.expanduser("~")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Local")).lower(),
        os.path.normpath(os.path.expanduser("~\\AppData\\Roaming")).lower(),
    }
    if src_abs.lower() in protected:
        return False, "Cannot relocate a top-level system root folder.", 0

    folder_size, _, _ = get_dir_stats(src_abs, max_depth=4)
    folder_name = os.path.basename(src_abs)

    if exact_target_dir and exact_target_dir.strip():
        target_abs = os.path.normpath(os.path.abspath(exact_target_dir.strip()))
        # If the user picked an existing parent directory (like D:\steamapps) that doesn't end with the folder name,
        # place the folder inside it (D:\steamapps\<FolderName>) so we never overwrite a parent folder!
        if os.path.exists(target_abs) and os.path.basename(target_abs).lower() != folder_name.lower():
            target_abs = os.path.join(target_abs, folder_name)
    else:
        parent_name = os.path.basename(os.path.dirname(src_abs))
        safe_target_name = (
            f"{parent_name}_{folder_name}"
            if parent_name.lower() not in {"roaming", "local", "locallow", "programdata"}
            else folder_name
        )
        dest_root_abs = os.path.normpath(os.path.abspath(dest_root))
        target_abs = os.path.join(dest_root_abs, safe_target_name)

    if target_abs.lower().startswith("c:\\"):
        return False, "Please choose a destination path on another drive (e.g. D:\\), not C:\\.", 0

    target_drive_root = os.path.splitdrive(target_abs)[0] + "\\"
    try:
        if not os.path.exists(target_drive_root):
            return False, f"⚠️ Target Drive Offline ({target_drive_root}): Please connect the destination drive first.", 0
        os.makedirs(os.path.dirname(target_abs), exist_ok=True)
        if os.path.exists(target_abs):
            target_abs = f"{target_abs}_{int(time.time())}"
    except (FileNotFoundError, PermissionError, OSError) as e:
        return False, f"⚠️ Target Drive Offline or unreachable ({target_drive_root}): {e}", 0

    backup_abs = src_abs + "_relocating_bak"
    try:
        # Step 1: Test if folder is locked by renaming it locally on C: first (instant atomic check!)
        os.rename(src_abs, backup_abs)
    except OSError as e:
        return False, f"Folder is currently in use by a running program. Close the app first ({e}).", 0

    try:
        # Step 2: Copy tree to destination drive
        shutil.copytree(backup_abs, target_abs, symlinks=True)

        # Step 3: Create Windows Directory Junction at original C: path pointing to new D: path
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", src_abs, target_abs],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not os.path.exists(src_abs):
            # Rollback if junction creation failed
            shutil.rmtree(target_abs, ignore_errors=True)
            os.rename(backup_abs, src_abs)
            return False, f"Failed to create directory junction: {proc.stderr or proc.stdout}", 0

        # Step 4: Remove the temporary C: backup now that the junction is live and verified
        shutil.rmtree(backup_abs, ignore_errors=True)
        # Step 5: Record the C: -> D: symlink/junction in junction_ledger.json
        record_junction(
            source_c_path=src_abs,
            target_d_path=target_abs,
            size_bytes=folder_size,
            size_fmt=format_bytes(folder_size),
            name=folder_name,
        )
        return True, f"Relocated to {target_abs} and linked via Junction!", folder_size
    except Exception as e:
        # Full rollback so user never loses data
        if not os.path.exists(src_abs) and os.path.exists(backup_abs):
            try:
                os.rename(backup_abs, src_abs)
            except OSError:
                pass
        return False, f"Relocation aborted and rolled back safely: {e}", 0


def get_dir_stats(
    path: str,
    max_depth: int = 3,
    current_depth: int = 0,
    excluded_subpaths: Set[str] = None,
    max_entries_budget: List[int] = None,
) -> Tuple[int, float, int]:
    """
    Ultra-fast recursive directory scanner using os.scandir's cached WIN32_FIND_DATA.
    Uses entry.stat(follow_symlinks=False).st_file_attributes & 0x400 to check reparse points
    with ZERO extra system calls, and caps total visited entries per root folder so folders with
    50,000 tiny files never stall the scan!
    Returns (total_bytes, latest_mtime, file_count).
    """
    total_size = 0
    latest_mtime = 0.0
    file_count = 0
    if max_entries_budget is None:
        max_entries_budget = [25000]

    try:
        with os.scandir(path) as it:
            for entry in it:
                if max_entries_budget[0] <= 0:
                    break
                max_entries_budget[0] -= 1
                try:
                    st = entry.stat(follow_symlinks=False)
                    # Skip symlinks, junctions, and OneDrive cloud-only files that aren't taking local C: space
                    if is_cloud_or_reparse_attrs(st.st_file_attributes):
                        continue
                    if entry.is_file(follow_symlinks=False):
                        total_size += st.st_size
                        file_count += 1
                        if st.st_mtime > latest_mtime:
                            latest_mtime = st.st_mtime
                    elif entry.is_dir(follow_symlinks=False):
                        if excluded_subpaths:
                            norm_e = os.path.normpath(entry.path).lower()
                            if norm_e in excluded_subpaths:
                                continue
                        if current_depth < max_depth:
                            sub_size, sub_mtime, sub_count = get_dir_stats(
                                entry.path,
                                max_depth,
                                current_depth + 1,
                                excluded_subpaths,
                                max_entries_budget,
                            )
                            total_size += sub_size
                            file_count += sub_count
                            if sub_mtime > latest_mtime:
                                latest_mtime = sub_mtime
                except (PermissionError, OSError):
                    continue
    except (PermissionError, OSError):
        pass

    if latest_mtime == 0.0:
        try:
            latest_mtime = os.path.getmtime(path)
        except OSError:
            latest_mtime = time.time()

    return total_size, latest_mtime, file_count


# Live Scan Progress State (queried by /api/progress)
SCAN_PROGRESS: Dict[str, Any] = {
    "active": False,
    "percent": 0,
    "stage": "Idle",
    "detail": "",
}


def update_progress(percent: int, stage: str, detail: str = ""):
    SCAN_PROGRESS["active"] = percent < 100
    SCAN_PROGRESS["percent"] = max(0, min(100, int(percent)))
    SCAN_PROGRESS["stage"] = stage
    SCAN_PROGRESS["detail"] = detail


def normalize_token(name: str) -> str:
    """Normalizes an application or vendor name for fuzzy matching."""
    cleaned = "".join(ch.lower() for ch in name if ch.isalnum() or ch == " ")
    return cleaned.strip()


def get_installed_software_tokens() -> Tuple[Set[str], List[Dict[str, str]]]:
    """
    Reads Windows Registry Uninstall keys and Program Files directories
    to build a set of known installed software and publisher tokens.
    """
    tokens: Set[str] = set()
    installed_list: List[Dict[str, str]] = []

    reg_paths = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]

    for root, subkey in reg_paths:
        try:
            with winreg.OpenKey(root, subkey) as key:
                num_subkeys = winreg.QueryInfoKey(key)[0]
                for i in range(num_subkeys):
                    try:
                        sub_name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, sub_name) as app_key:
                            display_name = ""
                            publisher = ""
                            install_loc = ""
                            try:
                                display_name, _ = winreg.QueryValueEx(app_key, "DisplayName")
                            except OSError:
                                pass
                            try:
                                publisher, _ = winreg.QueryValueEx(app_key, "Publisher")
                            except OSError:
                                pass
                            try:
                                install_loc, _ = winreg.QueryValueEx(app_key, "InstallLocation")
                            except OSError:
                                pass

                            if display_name:
                                installed_list.append({
                                    "name": str(display_name),
                                    "publisher": str(publisher),
                                })
                                for part in [display_name, publisher, sub_name]:
                                    if part:
                                        norm = normalize_token(str(part))
                                        if len(norm) >= 3:
                                            tokens.add(norm)
                                            for word in norm.split():
                                                if len(word) >= 4:
                                                    tokens.add(word)
                            if install_loc:
                                base_folder = os.path.basename(str(install_loc).rstrip("\\/"))
                                norm_loc = normalize_token(base_folder)
                                if len(norm_loc) >= 3:
                                    tokens.add(norm_loc)
                    except OSError:
                        continue
        except OSError:
            continue

    for pf_env in ["ProgramFiles", "ProgramFiles(x86)"]:
        pf_dir = os.environ.get(pf_env, "")
        if pf_dir and os.path.exists(pf_dir):
            try:
                with os.scandir(pf_dir) as it:
                    for entry in it:
                        if entry.is_dir():
                            norm = normalize_token(entry.name)
                            if len(norm) >= 3:
                                tokens.add(norm)
                                for word in norm.split():
                                    if len(word) >= 4:
                                        tokens.add(word)
            except OSError:
                pass

    return tokens, installed_list


SAFE_SYSTEM_VENDORS = {
    "microsoft", "windows", "google", "mozilla", "apple", "intel", "amd", "nvidia",
    "realtek", "adobe", "packages", "connecteddevicesplatform", "d3dscache",
    "fontcache", "publishers", "temp", "tmp", "crashdumps", "pip", "npm", "npmcache",
    "yarn", "nuget", "cargo", "rustup", "go build", "cef", "squirreltemp", "programs",
    "comms", "diagnostics", "application data", "history", "temporary internet files",
    "start menu", "templates", "themes", "default", "public", "package cache",
    "ssh", "git", "github", "vscode", "code", "cursor", "antigravity", "python",
    "steam", "discord", "spotify", "obs studio", "epicgameslauncher", "unrealengine"
}


def _is_subpath_of_any(candidate_path: str, claimed_roots: Set[str]) -> bool:
    norm_cand = os.path.normpath(os.path.abspath(candidate_path)).lower()
    cand_with_sep = norm_cand + "\\"
    for root in claimed_roots:
        if norm_cand == root or cand_with_sep.startswith(root + "\\"):
            return True
    return False


def _fast_file_signature(filepath: str, file_size: int) -> str:
    """
    Computes a fast content hash by reading the first 64KB, middle 64KB, and last 64KB of a file.
    Avoids reading gigabytes of disk IO unless chunks match!
    """
    h = hashlib.sha256()
    chunk = 65536
    with open(filepath, "rb") as f:
        if file_size <= chunk * 3:
            h.update(f.read())
        else:
            h.update(f.read(chunk))
            f.seek(file_size // 2)
            h.update(f.read(chunk))
            f.seek(max(0, file_size - chunk))
            h.update(f.read(chunk))
    return h.hexdigest()


class CDriveScanner:
    def __init__(self, min_size_mb: float = 15.0, dormant_days: int = 60):
        self.min_size_bytes = int(min_size_mb * 1024 * 1024)
        self.dormant_days = dormant_days
        self.now = time.time()

    def get_drive_overview(self, drive: str = "C:\\") -> Dict[str, Any]:
        try:
            usage = shutil.disk_usage(drive)
            used_pct = round((usage.used / usage.total) * 100, 1)
            return {
                "drive": drive,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "total_fmt": format_bytes(usage.total),
                "used_fmt": format_bytes(usage.used),
                "free_fmt": format_bytes(usage.free),
                "used_percent": used_pct,
                "status": "critical" if used_pct >= 90 else ("warning" if used_pct >= 75 else "healthy"),
            }
        except Exception as e:
            return {"error": str(e)}

    def scan_hidden_space_hogs(self, claimed_roots: Set[str]) -> List[Dict[str, Any]]:
        user_home = os.path.expanduser("~")
        local_appdata = os.environ.get("LOCALAPPDATA", os.path.join(user_home, "AppData", "Local"))
        roaming_appdata = os.environ.get("APPDATA", os.path.join(user_home, "AppData", "Roaming"))
        windir = os.environ.get("WINDIR", "C:\\Windows")

        known_targets = [
            {
                "name": "User Temp Directory",
                "path": os.path.join(local_appdata, "Temp"),
                "safety": "safe",
                "reason": "Temporary scratch files created by installers and apps. Unlocked files will be recycled.",
                "subcategory": "Temp & Caches",
            },
            {
                "name": "Windows System Temp",
                "path": os.path.join(windir, "Temp"),
                "safety": "safe",
                "reason": "System-level temporary files no longer needed after reboot.",
                "subcategory": "Temp & Caches",
            },
            {
                "name": "Application Crash Dumps",
                "path": os.path.join(local_appdata, "CrashDumps"),
                "safety": "safe",
                "reason": "Memory dump files (.dmp) created when apps crash. Only needed if debugging a crash.",
                "subcategory": "Crash & Error Reports",
            },
            {
                "name": "Windows Error Reporting (WER)",
                "path": os.path.join(local_appdata, "Microsoft", "Windows", "WER"),
                "safety": "safe",
                "reason": "Old Windows crash and diagnostic reports queued or archived locally.",
                "subcategory": "Crash & Error Reports",
            },
            {
                "name": "System Error Reporting Queue",
                "path": "C:\\ProgramData\\Microsoft\\Windows\\WER",
                "safety": "safe",
                "reason": "System-wide Windows error reports and crash dump archives.",
                "subcategory": "Crash & Error Reports",
            },
            {
                "name": "DirectX Shader Cache",
                "path": os.path.join(local_appdata, "D3DSCache"),
                "safety": "safe",
                "reason": "Compiled DirectX graphics shaders. Windows automatically rebuilds what is needed.",
                "subcategory": "GPU Shader Caches",
            },
            {
                "name": "NVIDIA DX/GL Shader Cache",
                "path": os.path.join(local_appdata, "NVIDIA", "DXCache"),
                "safety": "safe",
                "reason": "NVIDIA DirectX shader cache from games. Unlocked shaders are cleaned; active ones are skipped.",
                "subcategory": "GPU Shader Caches",
            },
            {
                "name": "NVIDIA GLCache",
                "path": os.path.join(local_appdata, "NVIDIA", "GLCache"),
                "safety": "safe",
                "reason": "NVIDIA OpenGL shader cache. Safe to purge.",
                "subcategory": "GPU Shader Caches",
            },
            {
                "name": "AMD DxCache",
                "path": os.path.join(local_appdata, "AMD", "DxCache"),
                "safety": "safe",
                "reason": "AMD DirectX shader cache. Rebuilt automatically as needed.",
                "subcategory": "GPU Shader Caches",
            },
            {
                "name": "Windows Update Download Cache",
                "path": os.path.join(windir, "SoftwareDistribution", "Download"),
                "safety": "safe",
                "reason": "Downloaded Windows Update packages that have already been installed.",
                "subcategory": "Windows Update & Installers",
            },
            {
                "name": "Windows Package Cache (Installer Backups)",
                "path": "C:\\ProgramData\\Package Cache",
                "safety": "caution",
                "reason": "Cached setup bundles (Visual C++, etc.) used for repairing/modifying apps. Often gigs of old installers.",
                "subcategory": "Windows Update & Installers",
            },
            {
                "name": "Squirrel Installer Temp / App Updates",
                "path": os.path.join(local_appdata, "SquirrelTemp"),
                "safety": "safe",
                "reason": "Leftover update staging files from Electron apps (Discord, Slack, Teams, Postman).",
                "subcategory": "Windows Update & Installers",
            },
            {
                "name": "Windows Explorer Thumbnail & Icon Cache",
                "path": os.path.join(local_appdata, "Microsoft", "Windows", "Explorer"),
                "safety": "safe",
                "reason": "Cached image/video thumbnails (thumbcache_*.db). Unlocked caches are recycled.",
                "subcategory": "Temp & Caches",
            },
            {
                "name": "pip Download Cache (Python)",
                "path": os.path.join(local_appdata, "pip", "Cache"),
                "safety": "safe",
                "reason": "Cached Python wheel packages from past pip installs. Safe to delete anytime.",
                "subcategory": "Package & App Caches",
            },
            {
                "name": "npm Cache (Node.js)",
                "path": os.path.join(local_appdata, "npm-cache"),
                "safety": "safe",
                "reason": "Cached Node.js tarballs downloaded during npm installs. Safe to delete.",
                "subcategory": "Package & App Caches",
            },
            {
                "name": "npm Cache (Roaming)",
                "path": os.path.join(roaming_appdata, "npm-cache"),
                "safety": "safe",
                "reason": "Legacy cached Node.js packages in Roaming AppData. Safe to delete.",
                "subcategory": "Package & App Caches",
            },
            {
                "name": "NuGet Fallback & HTTP Cache",
                "path": os.path.join(local_appdata, "NuGet", "v3-cache"),
                "safety": "safe",
                "reason": "Cached .NET NuGet packages downloaded during builds.",
                "subcategory": "Package & App Caches",
            },
            {
                "name": "HuggingFace / AI Model Cache",
                "path": os.path.join(user_home, ".cache", "huggingface"),
                "safety": "review",
                "reason": "Downloaded AI/LLM weights and datasets. Can be deleted if unused, or relocated to D: drive!",
                "subcategory": "Package & App Caches",
            },
        ]

        results = []
        valid_targets = []
        for item in known_targets:
            path = os.path.normpath(item["path"])
            if os.path.exists(path) and not is_reparse_point(path):
                valid_targets.append((item, path))

        # Parallelize known target size calculations across worker threads
        with ThreadPoolExecutor(max_workers=6) as pool:
            future_map = {
                pool.submit(get_dir_stats, path, 4): (item, path)
                for item, path in valid_targets
            }
            for fut in as_completed(future_map):
                item, path = future_map[fut]
                try:
                    size_bytes, latest_mtime, file_count = fut.result()
                except Exception:
                    continue
                if size_bytes >= 1 * 1024 * 1024 and file_count > 0:
                    claimed_roots.add(path.lower())
                    days_inactive = max(0, int((self.now - latest_mtime) / 86400))
                    results.append({
                        "id": f"hog_{abs(hash(path.lower()))}",
                        "name": item["name"],
                        "path": path,
                        "is_dir": True,
                        "category": "space_hogs",
                        "subcategory": item["subcategory"],
                        "size_bytes": size_bytes,
                        "size_fmt": format_bytes(size_bytes),
                        "file_count": file_count,
                        "days_inactive": days_inactive,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(latest_mtime)),
                        "safety": item["safety"],
                        "reason": item["reason"],
                    })

        cache_candidates = []
        for app_root_label, app_root in [("Local", local_appdata), ("Roaming", roaming_appdata)]:
            if not os.path.exists(app_root):
                continue
            try:
                with os.scandir(app_root) as it:
                    for entry in it:
                        if not entry.is_dir(follow_symlinks=False) or is_reparse_point(entry.path):
                            continue
                        for cache_sub in ["Cache", "Code Cache", "GPUCache", "DawnCache", "logs"]:
                            candidate = os.path.normpath(os.path.join(entry.path, cache_sub))
                            if os.path.exists(candidate) and os.path.isdir(candidate):
                                if not _is_subpath_of_any(candidate, claimed_roots):
                                    cache_candidates.append((app_root_label, entry.name, cache_sub, candidate))
            except OSError:
                pass

        with ThreadPoolExecutor(max_workers=6) as pool:
            fut_map = {
                pool.submit(get_dir_stats, cand[3], 3): cand
                for cand in cache_candidates
            }
            for fut in as_completed(fut_map):
                app_root_label, app_name, cache_sub, candidate = fut_map[fut]
                try:
                    sz, mtime, fcount = fut.result()
                except Exception:
                    continue
                if sz >= self.min_size_bytes and fcount > 0:
                    claimed_roots.add(candidate.lower())
                    days_old = max(0, int((self.now - mtime) / 86400))
                    results.append({
                        "id": f"cache_{abs(hash(candidate.lower()))}",
                        "name": f"{app_name} ({cache_sub})",
                        "path": candidate,
                        "is_dir": True,
                        "category": "space_hogs",
                        "subcategory": "App Internal Caches",
                        "size_bytes": sz,
                        "size_fmt": format_bytes(sz),
                        "file_count": fcount,
                        "days_inactive": days_old,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(mtime)),
                        "safety": "safe",
                        "reason": f"Internal {cache_sub} inside {app_name} ({app_root_label} AppData). Safe to clear when the app is closed.",
                    })

        results.sort(key=lambda x: x["size_bytes"], reverse=True)
        return results

    def scan_game_and_mod_leftovers(self, claimed_roots: Set[str]) -> List[Dict[str, Any]]:
        """
        Feature #3: Game Launcher, Mod Staging & Shader/Download Cache Scanner.
        Specifically hunts down:
        - Vortex / Nexus Mod Manager / CurseForge / ModOrganizer2 staging & download zips (`Roaming\\Vortex\\downloads`, `temp`)
        - Steam `steamapps\\downloading`, `steamapps\\temp`, `steamapps\\shadercache`, `steamapps\\workshop\\downloads`
        - Epic Games Launcher VaultCache / webcache
        - Orphaned / Huge Game Save & Replay folders in `Documents\\My Games` and `Saved Games`
        """
        user_home = os.path.expanduser("~")
        local_appdata = os.environ.get("LOCALAPPDATA", os.path.join(user_home, "AppData", "Local"))
        roaming_appdata = os.environ.get("APPDATA", os.path.join(user_home, "AppData", "Roaming"))

        game_targets = [
            (
                "Vortex Mod Downloads Archive",
                os.path.join(roaming_appdata, "Vortex", "downloads"),
                "safe",
                "Mod Manager Archives",
                "Downloaded mod .zip/.7z archives in Vortex. Once mods are installed/deployed, these zip backups aren't needed to play (or can be relocated to D: drive!).",
            ),
            (
                "Vortex Temp & Staging Cache",
                os.path.join(roaming_appdata, "Vortex", "temp"),
                "safe",
                "Mod Manager Archives",
                "Temporary mod extraction files left over by Vortex Mod Manager.",
            ),
            (
                "Steam Interrupted Update Downloads",
                "C:\\Program Files (x86)\\Steam\\steamapps\\downloading",
                "safe",
                "Game Launcher Caches",
                "Incomplete or paused Steam update staging files.",
            ),
            (
                "Steam Precompiled Shader Cache",
                "C:\\Program Files (x86)\\Steam\\steamapps\\shadercache",
                "safe",
                "Game Launcher Caches",
                "Steam shader caches. Automatically rebuilt when games launch.",
            ),
            (
                "Steam Installer Package Cache",
                "C:\\Program Files (x86)\\Steam\\appcache\\httpcache",
                "safe",
                "Game Launcher Caches",
                "Steam HTTP browser & store media cache.",
            ),
            (
                "Epic Games Vault & Web Cache",
                os.path.join(local_appdata, "EpicGamesLauncher", "Saved", "webcache_4430"),
                "safe",
                "Game Launcher Caches",
                "Epic Games Launcher web cache.",
            ),
            (
                "Unreal Engine Derived Data Cache",
                os.path.join(local_appdata, "UnrealEngine", "Common", "DerivedDataCache"),
                "safe",
                "Game Launcher Caches",
                "Compiled Unreal Engine asset/shader cache.",
            ),
        ]

        results = []
        for name, path, safety, subcat, reason in game_targets:
            norm_p = os.path.normpath(path)
            if os.path.exists(norm_p) and not is_reparse_point(norm_p):
                if _is_subpath_of_any(norm_p, claimed_roots):
                    continue
                sz, mtime, fcount = get_dir_stats(norm_p, max_depth=4)
                if sz >= self.min_size_bytes and fcount > 0:
                    claimed_roots.add(norm_p.lower())
                    days_old = max(0, int((self.now - mtime) / 86400))
                    results.append({
                        "id": f"game_{abs(hash(norm_p.lower()))}",
                        "name": name,
                        "path": norm_p,
                        "is_dir": True,
                        "category": "games_mods",
                        "subcategory": subcat,
                        "size_bytes": sz,
                        "size_fmt": format_bytes(sz),
                        "file_count": fcount,
                        "days_inactive": days_old,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(mtime)),
                        "safety": safety,
                        "reason": reason,
                    })

        # Scan Documents\My Games, Saved Games, and Steam common for dormant/leftover game folders
        game_roots = [
            ("Documents\\My Games", os.path.join(user_home, "Documents", "My Games"), "Game Saves & Replays"),
            ("Saved Games", os.path.join(user_home, "Saved Games"), "Game Saves & Replays"),
            ("Steam Library (C:)", "C:\\Program Files (x86)\\Steam\\steamapps\\common", "Steam Game Folders (C:)"),
        ]

        game_candidates = []
        for label, root_dir, subcat in game_roots:
            if not os.path.exists(root_dir):
                continue
            try:
                with os.scandir(root_dir) as it:
                    for entry in it:
                        try:
                            if not entry.is_dir(follow_symlinks=False) or is_reparse_point(entry.path):
                                continue
                            norm_entry = os.path.normpath(entry.path)
                            if not _is_subpath_of_any(norm_entry, claimed_roots):
                                game_candidates.append((label, subcat, entry.name, norm_entry))
                        except (PermissionError, OSError):
                            continue
            except (PermissionError, OSError):
                continue

        def _eval_game_dir(args):
            label, subcat, ename, norm_entry = args
            sz, mtime, fcount = get_dir_stats(norm_entry, max_depth=3)
            save_info = detect_save_game_signatures(norm_entry, max_depth=2) if sz >= self.min_size_bytes else {"has_saves": False, "samples": []}
            return label, subcat, ename, norm_entry, sz, mtime, fcount, save_info

        with ThreadPoolExecutor(max_workers=6) as pool:
            for label, subcat, ename, norm_entry, sz, mtime, fcount, save_info in pool.map(_eval_game_dir, game_candidates):
                if sz < self.min_size_bytes:
                    continue
                days_old = max(0, int((self.now - mtime) / 86400))
                claimed_roots.add(norm_entry.lower())
                has_saves = save_info.get("has_saves", False)
                save_note = (
                    f" [Contains Game Saves: {', '.join(save_info['samples'])} — Relocate or Backup before deleting!]"
                    if has_saves
                    else ""
                )
                results.append({
                    "id": f"gamedir_{abs(hash(norm_entry.lower()))}",
                    "name": f"{ename} ({label})",
                    "path": norm_entry,
                    "is_dir": True,
                    "has_saves": has_saves,
                    "save_samples": save_info.get("samples", []),
                    "category": "games_mods",
                    "subcategory": "Contains Save Files" if has_saves else subcat,
                    "size_bytes": sz,
                    "size_fmt": format_bytes(sz),
                    "file_count": fcount,
                    "days_inactive": days_old,
                    "last_modified": time.strftime("%Y-%m-%d", time.localtime(mtime)),
                    "safety": "caution" if has_saves else "review",
                    "reason": f"Game data folder in {label} ({format_bytes(sz)}), untouched for {days_old} days.{save_note}",
                })

        results.sort(key=lambda x: x["size_bytes"], reverse=True)
        return results

    def scan_orphaned_leftovers(self, claimed_roots: Set[str]) -> List[Dict[str, Any]]:
        installed_tokens, _ = get_installed_software_tokens()
        user_home = os.path.expanduser("~")
        roots = [
            ("AppData\\Roaming", os.environ.get("APPDATA", os.path.join(user_home, "AppData", "Roaming"))),
            ("AppData\\Local", os.environ.get("LOCALAPPDATA", os.path.join(user_home, "AppData", "Local"))),
            ("AppData\\LocalLow", os.path.join(user_home, "AppData", "LocalLow")),
            ("ProgramData", "C:\\ProgramData"),
        ]

        results = []
        orphan_candidates = []
        for root_label, root_path in roots:
            if not root_path or not os.path.exists(root_path):
                continue
            try:
                with os.scandir(root_path) as it:
                    for entry in it:
                        try:
                            if not entry.is_dir(follow_symlinks=False) or is_reparse_point(entry.path):
                                continue
                            norm_entry_path = os.path.normpath(entry.path)
                            if _is_subpath_of_any(norm_entry_path, claimed_roots):
                                continue

                            folder_name = entry.name
                            norm_name = normalize_token(folder_name)
                            if not norm_name or len(norm_name) < 2:
                                continue

                            if norm_name in SAFE_SYSTEM_VENDORS or any(
                                sv in norm_name for sv in ["microsoft", "windows", "google", "nvidia", "intel", "amd", "package cache"]
                            ):
                                continue

                            is_matched = False
                            if norm_name in installed_tokens:
                                is_matched = True
                            else:
                                words = [w for w in norm_name.split() if len(w) >= 4]
                                for w in words:
                                    if w in installed_tokens:
                                        is_matched = True
                                        break
                                if not is_matched:
                                    for tok in installed_tokens:
                                        if len(tok) >= 5 and (tok in norm_name or norm_name in tok):
                                            is_matched = True
                                            break

                            orphan_candidates.append((root_label, folder_name, norm_entry_path, is_matched))
                        except (PermissionError, OSError):
                            continue
            except (PermissionError, OSError):
                continue

        claimed_snapshot = set(claimed_roots)

        def _eval_orphan_candidate(args):
            root_label, folder_name, norm_entry_path, is_matched = args
            size_bytes, latest_mtime, file_count = get_dir_stats(
                norm_entry_path, max_depth=3, excluded_subpaths=claimed_snapshot
            )
            save_info = (
                detect_save_game_signatures(norm_entry_path, max_depth=2)
                if size_bytes >= self.min_size_bytes
                else {"has_saves": False, "samples": []}
            )
            return root_label, folder_name, norm_entry_path, is_matched, size_bytes, latest_mtime, file_count, save_info

        total_cands = max(1, len(orphan_candidates))
        completed_cands = 0

        with ThreadPoolExecutor(max_workers=6) as pool:
            future_map = {pool.submit(_eval_orphan_candidate, c): c for c in orphan_candidates}
            for fut in as_completed(future_map):
                completed_cands += 1
                if completed_cands % 6 == 0:
                    pct = 55 + int((completed_cands / total_cands) * 22)
                    update_progress(pct, "Analyzing AppData & ProgramData in Parallel...", f"Checked {completed_cands}/{total_cands} folders")
                try:
                    root_label, folder_name, norm_entry_path, is_matched, size_bytes, latest_mtime, file_count, save_info = fut.result()
                except Exception:
                    continue

                if size_bytes < self.min_size_bytes:
                    continue

                days_inactive = max(0, int((self.now - latest_mtime) / 86400))
                has_saves = save_info.get("has_saves", False)
                save_warning = (
                    f" [Contains Game Saves: {', '.join(save_info['samples'])} — Relocate or Backup before deleting!]"
                    if has_saves
                    else ""
                )

                if not is_matched:
                    claimed_roots.add(norm_entry_path.lower())
                    if has_saves:
                        safety = "caution"
                        status_tag = "Contains Game Saves"
                    else:
                        safety = "safe" if days_inactive >= 60 else "review"
                        status_tag = "Likely Uninstalled Leftover" if days_inactive >= 30 else "Unrecognized App Folder"

                    reason = (
                        f"No matching installed program found in Windows Registry or Program Files. "
                        f"Untouched for {days_inactive} days in {root_label}.{save_warning}"
                    )
                    results.append({
                        "id": f"orphan_{abs(hash(norm_entry_path.lower()))}",
                        "name": folder_name,
                        "path": norm_entry_path,
                        "is_dir": True,
                        "has_saves": has_saves,
                        "save_samples": save_info.get("samples", []),
                        "category": "orphaned_leftovers",
                        "subcategory": status_tag,
                        "size_bytes": size_bytes,
                        "size_fmt": format_bytes(size_bytes),
                        "file_count": file_count,
                        "days_inactive": days_inactive,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(latest_mtime)),
                        "safety": safety,
                        "reason": reason,
                    })
                elif days_inactive >= max(self.dormant_days, 90) and size_bytes >= 50 * 1024 * 1024:
                    claimed_roots.add(norm_entry_path.lower())
                    results.append({
                        "id": f"dormant_app_{abs(hash(norm_entry_path.lower()))}",
                        "name": folder_name,
                        "path": norm_entry_path,
                        "is_dir": True,
                        "has_saves": has_saves,
                        "save_samples": save_info.get("samples", []),
                        "category": "orphaned_leftovers",
                        "subcategory": "Contains Game Saves" if has_saves else "Dormant App Data (90+ Days)",
                        "size_bytes": size_bytes,
                        "size_fmt": format_bytes(size_bytes),
                        "file_count": file_count,
                        "days_inactive": days_inactive,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(latest_mtime)),
                        "safety": "caution" if has_saves else "review",
                        "reason": f"App data in {root_label} taking {format_bytes(size_bytes)} and untouched for {days_inactive} days.{save_warning}",
                    })

        results.sort(key=lambda x: x["size_bytes"], reverse=True)
        return results

    def scan_large_and_dormant_files(self, claimed_roots: Set[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Scans user profile directories for:
        1) Large & Dormant Files (forgotten .iso/.exe installers, .zip archives, videos)
        2) Exact Duplicate Files (Feature #4: two-pass size + fast chunk SHA-256 hash)
        """
        user_home = os.path.expanduser("~")
        target_dirs = [
            ("Downloads", os.path.join(user_home, "Downloads")),
            ("Desktop", os.path.join(user_home, "Desktop")),
            ("Documents", os.path.join(user_home, "Documents")),
            ("Videos", os.path.join(user_home, "Videos")),
            ("Pictures", os.path.join(user_home, "Pictures")),
        ]

        installer_exts = {".exe", ".msi", ".iso", ".img", ".msix", ".appx"}
        archive_exts = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2"}
        media_exts = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wav", ".flac"}
        disk_exts = {".vhdx", ".vhd", ".vmdk", ".ova", ".bak", ".dmp"}

        large_results = []
        seen_paths: Set[str] = set()
        # For duplicate detection: map file_size -> list of (path, mtime, name, folder_label)
        size_buckets: Dict[int, List[Tuple[str, float, str, str]]] = {}
        min_dup_bytes = max(10 * 1024 * 1024, self.min_size_bytes // 2)
        user_files_budget = [6000]

        def walk_user_folder(folder_label: str, path: str, depth: int = 0):
            if depth > 3 or user_files_budget[0] <= 0:
                return
            norm_dir = os.path.normpath(path).lower()
            if _is_subpath_of_any(norm_dir, claimed_roots):
                return

            try:
                with os.scandir(path) as it:
                    for entry in it:
                        if user_files_budget[0] <= 0:
                            break
                        user_files_budget[0] -= 1
                        try:
                            st = entry.stat(follow_symlinks=False)
                            # CRITICAL: Skip symlinks, junctions, and OneDrive cloud-only placeholders!
                            if is_cloud_or_reparse_attrs(st.st_file_attributes):
                                continue
                            entry_norm = os.path.normpath(entry.path)
                            entry_low = entry_norm.lower()
                            if _is_subpath_of_any(entry_low, claimed_roots):
                                continue

                            if entry.is_file(follow_symlinks=False):
                                if entry_low in seen_paths:
                                    continue
                                seen_paths.add(entry_low)

                                if st.st_size >= min_dup_bytes:
                                    size_buckets.setdefault(st.st_size, []).append(
                                        (entry_norm, st.st_mtime, entry.name, folder_label)
                                    )

                                if st.st_size < self.min_size_bytes:
                                    continue

                                ext = os.path.splitext(entry.name)[1].lower()
                                latest_touch = max(st.st_mtime, st.st_ctime)
                                days_old = max(0, int((self.now - latest_touch) / 86400))

                                if ext in installer_exts:
                                    subcat = "Forgotten Installers & ISOs"
                                    safety = "safe" if folder_label == "Downloads" or days_old >= 30 else "review"
                                    reason = f"Setup installer / disk image ({ext}) in {folder_label}. Usually not needed after installation."
                                elif ext in archive_exts:
                                    subcat = "Large Compressed Archives"
                                    safety = "review"
                                    reason = f"Compressed archive ({ext}) in {folder_label}, last modified {days_old} days ago."
                                elif ext in disk_exts:
                                    subcat = "Virtual Disks & Backups"
                                    safety = "caution"
                                    reason = f"Large disk image or backup file ({ext}) in {folder_label} ({days_old} days old)."
                                elif ext in media_exts:
                                    subcat = "Large Video & Media Files"
                                    safety = "review"
                                    reason = f"Large media file ({ext}) in {folder_label}, untouched for {days_old} days."
                                else:
                                    if days_old < self.dormant_days and st.st_size < 100 * 1024 * 1024:
                                        continue
                                    subcat = "Large / Dormant Files"
                                    safety = "review"
                                    reason = f"Large file in {folder_label}, untouched for {days_old} days."

                                large_results.append({
                                    "id": f"file_{abs(hash(entry_low))}",
                                    "name": entry.name,
                                    "path": entry_norm,
                                    "is_dir": False,
                                    "category": "large_dormant",
                                    "subcategory": subcat,
                                    "size_bytes": st.st_size,
                                    "size_fmt": format_bytes(st.st_size),
                                    "file_count": 1,
                                    "days_inactive": days_old,
                                    "last_modified": time.strftime("%Y-%m-%d", time.localtime(st.st_mtime)),
                                    "safety": safety,
                                    "reason": reason,
                                })
                            elif entry.is_dir(follow_symlinks=False):
                                if entry.name in {"node_modules", ".git", ".venv", "venv", "__pycache__"}:
                                    if entry_low in seen_paths:
                                        continue
                                    sz, mtime, fcount = get_dir_stats(entry_norm, max_depth=3)
                                    if sz >= self.min_size_bytes:
                                        seen_paths.add(entry_low)
                                        claimed_roots.add(entry_low)
                                        days_old = max(0, int((self.now - mtime) / 86400))
                                        large_results.append({
                                            "id": f"devdir_{abs(hash(entry_low))}",
                                            "name": f"{os.path.basename(path)}/{entry.name}",
                                            "path": entry_norm,
                                            "is_dir": True,
                                            "category": "large_dormant",
                                            "subcategory": "Reconstructible Dev Folders",
                                            "size_bytes": sz,
                                            "size_fmt": format_bytes(sz),
                                            "file_count": fcount,
                                            "days_inactive": days_old,
                                            "last_modified": time.strftime("%Y-%m-%d", time.localtime(mtime)),
                                            "safety": "safe" if entry.name in {"node_modules", "__pycache__"} else "review",
                                            "reason": f"Dependency/environment folder ({entry.name}) in {folder_label}, {days_old} days old.",
                                        })
                                    continue
                                walk_user_folder(folder_label, entry_norm, depth + 1)
                        except (PermissionError, OSError):
                            continue
            except (PermissionError, OSError):
                pass

        for idx, (label, dpath) in enumerate(target_dirs):
            if os.path.exists(dpath):
                update_progress(80 + idx * 2, f"Scanning {label} Folder...", dpath)
                user_files_budget[0] = 6000
                walk_user_folder(label, dpath, 0)

        # Pass 2: Find exact duplicate files by hashing size collisions (capped so it never stalls)
        update_progress(90, "Checking for Duplicate Files...", "Comparing same-size files...")
        duplicate_results = []
        dup_paths_set: Set[str] = set()
        checked_groups = 0
        for fsize, candidates in size_buckets.items():
            if len(candidates) < 2:
                continue
            checked_groups += 1
            if checked_groups > 40:
                break
            hash_groups: Dict[str, List[Tuple[str, float, str, str]]] = {}
            for c_path, c_mtime, c_name, c_label in candidates[:10]:
                try:
                    sig = _fast_file_signature(c_path, fsize)
                    hash_groups.setdefault(sig, []).append((c_path, c_mtime, c_name, c_label))
                except (PermissionError, OSError):
                    continue

            for sig, matches in hash_groups.items():
                if len(matches) < 2:
                    continue
                # Sort by oldest mtime first so index 0 is kept as the "Original", and copies 1..N are flagged as duplicates!
                matches.sort(key=lambda x: x[1])
                orig_path, _, orig_name, _ = matches[0]
                for dup_path, dup_mtime, dup_name, dup_label in matches[1:]:
                    dup_paths_set.add(dup_path.lower())
                    days_old = max(0, int((self.now - dup_mtime) / 86400))
                    duplicate_results.append({
                        "id": f"dup_{abs(hash(dup_path.lower()))}",
                        "name": f"{dup_name} (Duplicate Copy)",
                        "path": dup_path,
                        "is_dir": False,
                        "category": "duplicates",
                        "subcategory": "Exact Duplicate File",
                        "size_bytes": fsize,
                        "size_fmt": format_bytes(fsize),
                        "file_count": 1,
                        "days_inactive": days_old,
                        "last_modified": time.strftime("%Y-%m-%d", time.localtime(dup_mtime)),
                        "safety": "safe",
                        "reason": f"100% byte-identical duplicate of '{orig_name}' ({orig_path}). Original will be kept.",
                    })

        # Remove any file from large_results that is already listed as a duplicate copy so it's never listed twice
        large_results = [r for r in large_results if r["path"].lower() not in dup_paths_set]
        large_results.sort(key=lambda x: x["size_bytes"], reverse=True)
        duplicate_results.sort(key=lambda x: x["size_bytes"], reverse=True)
        return large_results[:150], duplicate_results[:100]

    def scan_system_insights(self) -> List[Dict[str, Any]]:
        insights = []
        checks = [
            (
                "C:\\hiberfil.sys",
                "Windows Hibernation File (hiberfil.sys)",
                "Reserves RAM-sized disk space for Hibernate mode. If you don't use Hibernate, disable it to instantly free this space.",
                "powercfg /hibernate off",
            ),
            (
                "C:\\pagefile.sys",
                "Windows Virtual Memory (pagefile.sys)",
                "Used by Windows as overflow RAM. Can be capped or moved to D: drive via System Properties -> Advanced -> Virtual Memory.",
                "SystemPropertiesPerformance.exe",
            ),
            (
                "C:\\swapfile.sys",
                "Modern App Swap File (swapfile.sys)",
                "Used by Windows for UWP / Microsoft Store app memory paging.",
                "",
            ),
            (
                "C:\\Windows.old",
                "Previous Windows Installation (Windows.old)",
                "Backup of an older Windows build after a major update. Can be safely removed via Windows Disk Cleanup.",
                "cleanmgr.exe /d C",
            ),
        ]
        for path, title, advice, cmd_hint in checks:
            try:
                if os.path.exists(path):
                    if os.path.isdir(path):
                        sz, _, _ = get_dir_stats(path, max_depth=2)
                    else:
                        sz = os.path.getsize(path)
                    if sz > 0:
                        insights.append({
                            "name": title,
                            "path": path,
                            "size_bytes": sz,
                            "size_fmt": format_bytes(sz),
                            "advice": advice,
                            "command": cmd_hint,
                        })
            except OSError:
                try:
                    find_data = wintypes.WIN32_FIND_DATAW()
                    handle = ctypes.windll.kernel32.FindFirstFileW(path, ctypes.byref(find_data))
                    if handle != -1 and handle != 0xFFFFFFFFFFFFFFFF:
                        ctypes.windll.kernel32.FindClose(handle)
                        sz = (find_data.nFileSizeHigh << 32) + find_data.nFileSizeLow
                        if sz > 0:
                            insights.append({
                                "name": title,
                                "path": path,
                                "size_bytes": sz,
                                "size_fmt": format_bytes(sz),
                                "advice": advice,
                                "command": cmd_hint,
                            })
                except Exception:
                    pass
        return insights

    def run_full_scan(self) -> Dict[str, Any]:
        t0 = time.time()
        claimed_roots: Set[str] = set()
        update_progress(5, "Checking Drive & Recycle Bin Status", "Querying C:\\ capacity and Recycle Bin...")
        drive_info = self.get_drive_overview("C:\\")
        recycle_bin = get_recycle_bin_status()
        target_drives = get_available_target_drives()

        def safe_stage(fn, *args, default=None):
            try:
                return fn(*args)
            except Exception as e:
                print(f"[Scanner Stage Warning] {fn.__name__}: {e}")
                return default

        update_progress(15, "Scanning Hidden System & App Caches", "Checking Temp, Shader Caches, CrashDumps & Package Caches...")
        space_hogs = safe_stage(self.scan_hidden_space_hogs, claimed_roots, default=[])

        update_progress(35, "Scanning Game Launchers & Mod Staging", "Checking Vortex, Steam, Epic, Documents\\My Games & Saved Games...")
        games_mods = safe_stage(self.scan_game_and_mod_leftovers, claimed_roots, default=[])

        update_progress(55, "Hunting Orphaned AppData & ProgramData Leftovers", "Cross-referencing AppData & ProgramData against Windows Uninstall Registry...")
        orphans = safe_stage(self.scan_orphaned_leftovers, claimed_roots, default=[])

        update_progress(80, "Scanning User Folders & Duplicate Files", "Checking Downloads, Desktop, Videos & computing fast SHA-256 signatures...")
        large_files, duplicates = safe_stage(self.scan_large_and_dormant_files, claimed_roots, default=([], []))

        update_progress(95, "Checking Windows OS Storage Files", "Inspecting hiberfil.sys, pagefile.sys & Windows.old...")
        system_insights = safe_stage(self.scan_system_insights, default=[])
        active_junctions = safe_stage(list_active_junctions, default=[])

        all_items = space_hogs + games_mods + orphans + large_files + duplicates
        all_items.sort(key=lambda x: x["size_bytes"], reverse=True)

        total_reclaimable = sum(item["size_bytes"] for item in all_items)
        safe_reclaimable = sum(item["size_bytes"] for item in all_items if item["safety"] == "safe")

        elapsed = round(time.time() - t0, 2)
        update_progress(100, "Scan Complete", f"Found {format_bytes(total_reclaimable)} in {elapsed}s")
        return {
            "scan_time_sec": elapsed,
            "drive": drive_info,
            "recycle_bin": recycle_bin,
            "target_drives": target_drives,
            "junctions": active_junctions,
            "summary": {
                "total_items": len(all_items),
                "total_reclaimable_bytes": total_reclaimable,
                "total_reclaimable_fmt": format_bytes(total_reclaimable),
                "safe_reclaimable_bytes": safe_reclaimable,
                "safe_reclaimable_fmt": format_bytes(safe_reclaimable),
                "counts": {
                    "space_hogs": len(space_hogs),
                    "games_mods": len(games_mods),
                    "orphaned_leftovers": len(orphans),
                    "large_dormant": len(large_files),
                    "duplicates": len(duplicates),
                    "junctions": len(active_junctions),
                },
                "sizes": {
                    "space_hogs": sum(x["size_bytes"] for x in space_hogs),
                    "space_hogs_fmt": format_bytes(sum(x["size_bytes"] for x in space_hogs)),
                    "games_mods": sum(x["size_bytes"] for x in games_mods),
                    "games_mods_fmt": format_bytes(sum(x["size_bytes"] for x in games_mods)),
                    "orphaned_leftovers": sum(x["size_bytes"] for x in orphans),
                    "orphaned_leftovers_fmt": format_bytes(sum(x["size_bytes"] for x in orphans)),
                    "large_dormant": sum(x["size_bytes"] for x in large_files),
                    "large_dormant_fmt": format_bytes(sum(x["size_bytes"] for x in large_files)),
                    "duplicates": sum(x["size_bytes"] for x in duplicates),
                    "duplicates_fmt": format_bytes(sum(x["size_bytes"] for x in duplicates)),
                },
            },
            "items": all_items,
            "system_insights": system_insights,
        }
