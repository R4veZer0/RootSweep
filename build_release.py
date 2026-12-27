import os
import sys
import subprocess
from version import APP_NAME, APP_VERSION
from generate_icon import generate_app_icon

ROOT = os.path.dirname(os.path.abspath(__file__))

ISCC_PATHS = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
]


def find_iscc() -> str:
    for p in ISCC_PATHS:
        if os.path.exists(p):
            return p
    raise FileNotFoundError("Inno Setup 6 compiler (ISCC.exe) not found.")


def run_cmd(cmd: list, label: str):
    print(f"\n==> {label}...")
    res = subprocess.run(cmd, cwd=ROOT)
    if res.returncode != 0:
        raise RuntimeError(f"Step failed: {label}")


def build_release():
    print("=" * 68)
    print(f"  Building {APP_NAME} v{APP_VERSION} Official Windows Setup & Updater (.exe)")
    print("=" * 68)

    # Ensure custom 256x256 application icon exists
    icon_path = os.path.join(ROOT, "static", "icon.ico")
    generate_app_icon(icon_path)

    # Step 1: Compile the core desktop application with PyInstaller (--onedir for instant startup!)
    run_cmd(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--onedir",
            "--windowed",
            "--name",
            APP_NAME,
            "--icon",
            icon_path,
            "--add-data",
            "static;static",
            "--collect-data",
            "certifi",
            "app.py",
        ],
        f"Step 1/2: Building application directory (dist\\{APP_NAME})",
    )

    # Step 2: Compile the standard Windows Installer using Inno Setup 6 (ISCC.exe)
    iscc_exe = find_iscc()
    run_cmd(
        [
            iscc_exe,
            f"/DMyAppVersion={APP_VERSION}",
            "setup.iss",
        ],
        f"Step 2/2: Compiling standard Windows Installer with Inno Setup 6 ({APP_NAME}_Setup.exe)",
    )

    final_setup = os.path.join(ROOT, f"{APP_NAME}_Setup.exe")
    size_mb = os.path.getsize(final_setup) / (1024 * 1024)
    print("\n" + "=" * 68)
    print(f"  BUILD SUCCESSFUL!")
    print(f"  Standard Windows Installer: {final_setup} ({size_mb:.1f} MB)")
    print(f"  - Standard Windows Setup Wizard (Inno Setup 6)")
    print(f"  - New Users     : Installs {APP_NAME} v{APP_VERSION} + Start Menu/Desktop Shortcuts")
    print(f"  - Existing Users: Automatically Upgrades existing install in-place to v{APP_VERSION}")
    print("=" * 68)


if __name__ == "__main__":
    build_release()
