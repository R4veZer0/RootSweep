import os
import uuid
import ctypes
from ctypes import wintypes
import subprocess
from typing import List, Dict, Any, Tuple

# Windows Restart Manager (rstrtmgr.dll) constants & structures
CCH_RM_SESSION_KEY = 32
CCH_RM_MAX_APP_NAME = 255
CCH_RM_MAX_SVC_NAME = 63
ERROR_MORE_DATA = 234


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [
        ("dwProcessId", wintypes.DWORD),
        ("ProcessStartTime", FILETIME),
    ]


class RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [
        ("Process", RM_UNIQUE_PROCESS),
        ("strAppName", wintypes.WCHAR * (CCH_RM_MAX_APP_NAME + 1)),
        ("strServiceShortName", wintypes.WCHAR * (CCH_RM_MAX_SVC_NAME + 1)),
        ("ApplicationType", wintypes.ULONG),
        ("AppStatus", wintypes.ULONG),
        ("TSSessionId", wintypes.DWORD),
        ("bRestartable", wintypes.BOOL),
    ]


def _collect_candidate_files(target_path: str, max_files: int = 64) -> List[str]:
    """
    Collects up to `max_files` files inside `target_path` (or the file itself)
    to register with the Windows Restart Manager session.
    """
    abs_path = os.path.normpath(os.path.abspath(target_path))
    if not os.path.exists(abs_path):
        return []
    if os.path.isfile(abs_path):
        return [abs_path]

    files: List[str] = []

    def walk_dir(dpath: str, depth: int = 0):
        if depth > 2 or len(files) >= max_files:
            return
        try:
            with os.scandir(dpath) as it:
                for entry in it:
                    if len(files) >= max_files:
                        break
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if st.st_file_attributes & 0x400:
                            continue
                        if entry.is_file(follow_symlinks=False):
                            files.append(os.path.normpath(entry.path))
                        elif entry.is_dir(follow_symlinks=False):
                            walk_dir(entry.path, depth + 1)
                    except OSError:
                        continue
        except OSError:
            pass

    walk_dir(abs_path, 0)
    return files


def get_locking_processes(target_path: str, max_files: int = 64) -> List[Dict[str, Any]]:
    """
    Uses Windows Restart Manager (`rstrtmgr.dll`) via ctypes to identify processes
    currently holding open file locks on `target_path` (or files inside `target_path`).
    Returns a deduplicated list of dicts: [{"pid": int, "name": str, "service": str, "restartable": bool}]
    """
    candidate_files = _collect_candidate_files(target_path, max_files=max_files)
    if not candidate_files:
        return []

    try:
        rstrtmgr = ctypes.windll.rstrtmgr
    except AttributeError:
        return []

    session_handle = wintypes.DWORD(0)
    session_key = (wintypes.WCHAR * (CCH_RM_SESSION_KEY + 1))()
    res = rstrtmgr.RmStartSession(ctypes.byref(session_handle), 0, session_key)
    if res != 0:
        return []

    processes: List[Dict[str, Any]] = []
    seen_pids = set()

    try:
        count = len(candidate_files)
        file_array = (wintypes.LPCWSTR * count)(*candidate_files)
        res = rstrtmgr.RmRegisterResources(
            session_handle,
            wintypes.UINT(count),
            file_array,
            0,
            None,
            0,
            None,
        )
        if res != 0:
            return []

        proc_info_needed = wintypes.UINT(0)
        proc_info_count = wintypes.UINT(0)
        reboot_reasons = wintypes.DWORD(0)

        res = rstrtmgr.RmGetList(
            session_handle,
            ctypes.byref(proc_info_needed),
            ctypes.byref(proc_info_count),
            None,
            ctypes.byref(reboot_reasons),
        )

        if res == ERROR_MORE_DATA and proc_info_needed.value > 0:
            proc_info_count.value = proc_info_needed.value
            rg_affected = (RM_PROCESS_INFO * proc_info_count.value)()
            res = rstrtmgr.RmGetList(
                session_handle,
                ctypes.byref(proc_info_needed),
                ctypes.byref(proc_info_count),
                rg_affected,
                ctypes.byref(reboot_reasons),
            )
            if res == 0:
                my_pid = os.getpid()
                for i in range(proc_info_count.value):
                    pinfo = rg_affected[i]
                    pid = int(pinfo.Process.dwProcessId)
                    if pid <= 0 or pid == my_pid or pid in seen_pids:
                        continue
                    seen_pids.add(pid)
                    processes.append({
                        "pid": pid,
                        "name": str(pinfo.strAppName or f"PID {pid}"),
                        "service": str(pinfo.strServiceShortName or ""),
                        "restartable": bool(pinfo.bRestartable),
                    })
    finally:
        rstrtmgr.RmEndSession(session_handle)

    return processes


def terminate_locking_processes(pids: List[int]) -> Tuple[bool, str]:
    """
    Gracefully or forcefully terminates user-selected locking PIDs (excluding core Windows system processes)
    so a locked cache or folder can be cleaned or relocated.
    """
    if not pids:
        return False, "No process IDs specified."

    killed = []
    failed = []
    my_pid = os.getpid()

    for pid in pids:
        try:
            pid_int = int(pid)
            if pid_int <= 4 or pid_int == my_pid:
                continue
            proc = subprocess.run(
                ["taskkill", "/PID", str(pid_int), "/F"],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                killed.append(pid_int)
            else:
                failed.append(pid_int)
        except Exception:
            failed.append(pid)

    if killed:
        return True, f"Closed {len(killed)} locking process(es) (PID: {', '.join(map(str, killed))})."
    return False, f"Could not close process(es) (PID: {', '.join(map(str, failed))})."
