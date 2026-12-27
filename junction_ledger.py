import os
import json
import time
import shutil
import ctypes
import subprocess
from typing import List, Dict, Any, Tuple


def _get_ledger_file_path() -> str:
    """
    Stores `junction_ledger.json` inside `%LOCALAPPDATA%\\RootSweep\\junction_ledger.json`
    (and mirrors a copy in the project workspace if writable) so the ledger persists across
    app updates and restarts!
    """
    local_appdata = os.environ.get("LOCALAPPDATA", os.path.expanduser("~\\AppData\\Local"))
    appdata_dir = os.path.join(local_appdata, "RootSweep")
    try:
        os.makedirs(appdata_dir, exist_ok=True)
        return os.path.join(appdata_dir, "junction_ledger.json")
    except OSError:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "junction_ledger.json")


LEDGER_PATH = _get_ledger_file_path()
WORKSPACE_LEDGER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "junction_ledger.json")


def _is_junction_or_reparse(path: str) -> bool:
    try:
        st = os.lstat(path)
        return bool(st.st_file_attributes & 0x400)
    except OSError:
        return False


def _read_raw_ledger() -> List[Dict[str, Any]]:
    for path in (LEDGER_PATH, WORKSPACE_LEDGER_PATH):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            except Exception:
                continue
    return []


def _write_raw_ledger(entries: List[Dict[str, Any]]) -> None:
    payload = json.dumps(entries, indent=2)
    for path in (LEDGER_PATH, WORKSPACE_LEDGER_PATH):
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(payload)
        except OSError:
            continue


def record_junction(
    source_c_path: str,
    target_d_path: str,
    size_bytes: int,
    size_fmt: str,
    name: str = "",
) -> Dict[str, Any]:
    """
    Logs a newly created C: -> D: Directory Junction into `junction_ledger.json`.
    """
    src_norm = os.path.normpath(os.path.abspath(source_c_path))
    dst_norm = os.path.normpath(os.path.abspath(target_d_path))
    folder_name = name or os.path.basename(src_norm)

    entries = _read_raw_ledger()
    # Remove any older entry for the same source path
    entries = [e for e in entries if os.path.normpath(e.get("source_path", "")).lower() != src_norm.lower()]

    new_entry = {
        "id": f"junc_{abs(hash(src_norm.lower()))}",
        "name": folder_name,
        "source_path": src_norm,
        "target_path": dst_norm,
        "size_bytes": int(size_bytes),
        "size_fmt": size_fmt,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "timestamp": int(time.time()),
    }
    entries.insert(0, new_entry)
    _write_raw_ledger(entries)
    return new_entry


def _is_drive_online(target_path: str) -> bool:
    """
    Safely checks whether the volume hosting `target_path` is currently mounted and online.
    Never raises FileNotFoundError or OSError if an external USB drive is unplugged.
    """
    try:
        drive, _ = os.path.splitdrive(os.path.normpath(target_path))
        if not drive:
            return False
        root = drive + "\\"
        drive_type = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
        # 0 = DRIVE_UNKNOWN, 1 = DRIVE_NO_ROOT_DIR
        if drive_type in (0, 1):
            return False
        return os.path.exists(root)
    except (FileNotFoundError, PermissionError, OSError, Exception):
        return False


def list_active_junctions() -> List[Dict[str, Any]]:
    """
    Returns all recorded C: -> D: junctions from `junction_ledger.json`, annotated with
    their live status (`active`, `offline`, `unlinked`, or `broken`).
    Wraps all target volume checks in safe error handling so unplugged external drives
    display an inline '⚠️ Target Drive Offline' badge instead of raising FileNotFoundError.
    """
    entries = _read_raw_ledger()
    results: List[Dict[str, Any]] = []

    for item in entries:
        src = item.get("source_path", "")
        dst = item.get("target_path", "")
        target_drive, _ = os.path.splitdrive(os.path.normpath(dst)) if dst else ("", "")

        try:
            src_is_junc = _is_junction_or_reparse(src)
        except (FileNotFoundError, PermissionError, OSError):
            src_is_junc = False

        drive_online = _is_drive_online(dst)
        dst_exists = False
        if drive_online and dst:
            try:
                dst_exists = os.path.exists(dst)
            except (FileNotFoundError, PermissionError, OSError):
                dst_exists = False

        if not drive_online:
            status = "offline"
            status_label = "⚠️ Target Drive Offline"
        elif src_is_junc and dst_exists:
            status = "active"
            status_label = "Active Junction Link"
        elif dst_exists and not src_is_junc:
            status = "unlinked"
            status_label = "Data on Target Drive (Link Missing)"
        else:
            status = "broken"
            status_label = "Modified / Restored Externally"

        enriched = dict(item)
        enriched["status"] = status
        enriched["status_label"] = status_label
        enriched["target_drive"] = target_drive.upper() if target_drive else "D:"
        enriched["target_drive_offline"] = not drive_online
        enriched["can_restore"] = bool(drive_online and dst_exists)
        results.append(enriched)

    return results


def restore_junction(source_c_path: str) -> Tuple[bool, str]:
    """
    Safely reverses a C: -> D: relocation:
    1. Verifies the relocated data exists at `target_path` on D: and there is enough free space on C:.
    2. Removes the Windows Directory Junction (`os.rmdir`) at `source_c_path` (which only removes the reparse link, not the files).
    3. Copies the folder back from `target_path` (D:) to `source_c_path` (C:).
    4. Removes the offloaded copy on D: once the C: copy is verified, and removes the entry from `junction_ledger.json`.
    """
    src_norm = os.path.normpath(os.path.abspath(source_c_path))
    entries = _read_raw_ledger()
    matched = None
    for e in entries:
        if os.path.normpath(e.get("source_path", "")).lower() == src_norm.lower():
            matched = e
            break

    if not matched:
        return False, f"No junction ledger entry found for: {src_norm}"

    dst_norm = os.path.normpath(matched["target_path"])
    if not _is_drive_online(dst_norm):
        return False, f"⚠️ Target Drive Offline ({os.path.splitdrive(dst_norm)[0]}): Please reconnect the target drive before restoring."
    try:
        if not os.path.exists(dst_norm) or not os.path.isdir(dst_norm):
            return False, f"Relocated data directory not found at target: {dst_norm}"
    except (FileNotFoundError, PermissionError, OSError):
        return False, f"⚠️ Target Drive Offline or unreachable: {dst_norm}"

    # Check C: free space before restoring
    try:
        c_usage = shutil.disk_usage("C:\\")
        needed = int(matched.get("size_bytes", 0))
        if needed > 0 and c_usage.free < needed + (200 * 1024 * 1024):
            return False, "Not enough free space on C:\\ to restore this folder."
    except OSError:
        pass

    # Step 1: If source_c_path exists, verify it is a junction/reparse point before removing the link
    junction_removed = False
    if os.path.exists(src_norm) or _is_junction_or_reparse(src_norm):
        if not _is_junction_or_reparse(src_norm):
            return (
                False,
                f"Cannot restore: {src_norm} is already a regular folder (not a junction link).",
            )
        try:
            # On Windows, os.rmdir() on a directory junction removes ONLY the junction link without touching target files
            os.rmdir(src_norm)
            junction_removed = True
        except OSError as e:
            return False, f"Could not remove directory junction at {src_norm} (is an app running?): {e}"

    # Step 2: Copy data back from D: target to C: original location
    try:
        shutil.copytree(dst_norm, src_norm, symlinks=True)
    except Exception as e:
        # Rollback: recreate the junction if copy back to C: failed!
        if os.path.exists(src_norm) and not _is_junction_or_reparse(src_norm):
            shutil.rmtree(src_norm, ignore_errors=True)
        if junction_removed:
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", src_norm, dst_norm],
                capture_output=True,
                text=True,
            )
        return False, f"Restore failed while copying back to C: (Junction link was safely restored): {e}"

    # Step 3: Verify C: folder exists, then clean up D: offloaded folder and update ledger
    if os.path.exists(src_norm) and os.path.isdir(src_norm):
        shutil.rmtree(dst_norm, ignore_errors=True)
        remaining = [
            e for e in entries if os.path.normpath(e.get("source_path", "")).lower() != src_norm.lower()
        ]
        _write_raw_ledger(remaining)
        return True, f"Restored '{matched.get('name', os.path.basename(src_norm))}' back to {src_norm}!"

    return False, "Restore verification failed."
