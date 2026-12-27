# RootSweep v1.0.0

**When your `C:` drive is maxed out—even after you've uninstalled everything you can.**

**RootSweep** is a fast, non-destructive Windows `C:` drive storage orchestrator, diagnostic scanner, and NTFS Directory Junction pipeline. It uncovers hidden gigabytes that standard uninstallers and Windows Storage Settings miss—orphaned `AppData` & `ProgramData` leftovers, bloated GPU shader caches, mod manager download archives, dormant installers, and duplicate files—while keeping **you** in 100% control of what gets recycled or relocated.

[![Latest Release](https://img.shields.io/github/v/release/R4veZer0/RootSweep?label=Download%20Latest&style=for-the-badge)](https://github.com/R4veZer0/RootSweep/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078D6?style=for-the-badge&logo=windows)](https://github.com/R4veZer0/RootSweep/releases/latest)

---

## Key Features in v1.0.0

### 1. Flexible Dual-Drive NTFS Pipeline & Live Projections
- **Source (`C:`) Capacity Ring Gauge**: Real-time SVG capacity gauge showing used/free capacity and projected space reclaimed by your current selection.
- **Target NTFS Volume Selector**: Automatically detects all mounted, writable NTFS secondary drives (`D:\`, `E:\`, etc.) and displays live **Projections** (`C:` space freed vs. target drive space used).
- **External Target Drive Offline Watchdog**: Safely handles disconnected external USB drives with an inline **`⚠️ Target Drive Offline`** status badge instead of raising filesystem errors.

### 2. Three-Pane Orchestrator Workspace
- **35% Visual Treemap Canvas**: Sub-100ms rounded-block treemap with category-coded gradients (AI & App Leftovers, Games & Mod Staging, Media & Large Files, Temp & Caches), hover tooltips, and automatic label suppression on small blocks (`< 60x40px`).
- **40% / 65% Diagnostic Table**: Clean, searchable, sortable findings table with inline **`Relocate to D:`** and **`Inspect`** actions. Collapsing the Inspector Drawer via `[✕]` or `Escape` expands the table smoothly to `65%`.
- **25% Slide-Over Inspector Drawer**: Displays the full path with 1-click Windows Explorer reveal, **Save Guard** status, plain-English safety explanation, interactive subfolder drill-down, live Windows Restart Manager (`rstrtmgr.dll`) process lock detection with **Force Unblock**, and direct action buttons.

### 3. Zero-Breakage Directory Junction Offloads (`mklink /J`) & Rollback Ledger
- Move large folders (Steam games, Vortex mod archives, AI model caches, etc.) off `C:` onto any writable NTFS target drive while leaving a transparent **Windows Directory Junction** at the original `C:` path.
- Every relocation is recorded in `junction_ledger.json` and surfaced in the **Relocated Links (`C: → D:`)** tab for 1-click rollback back to `C:`.

### 4. Expanded Save-Game Heuristic Guardrail
- Shallow, sub-second directory inspection (`max_depth <= 2`) protects story choices, modern game engines, and emulator saves:
  - **Exact Filenames**: `prefs.prop`, `sync.dat`, `savedata.bin`, `metadata.9.json`
  - **Extensions**: `*.asav` (Unreal Engine), `*.sl3`, `*.co2` (FromSoftware), `*.srm`, `*.state*`, `*.savestate`, `*.mcd`, `*.mcr`, `*.gci`, `*.ps2` (Emulators), `*.sav`, `*.save`, `*.slot`
  - **Filename Patterns**: `*.dlog`, `*.save.bak`, `*.sav.bak`, `save_*`, `savedata*`, `savegame*`
  - **Folder Path Tokens**: `telltale games`, `saved games`, `savegames`, `savedata`, `saves`, `\remote\`
- Matching folders are flagged with **`💾 Contains Game Saves`** (`Caution`) and excluded from auto-selection.

### 5. Pre-Flight Confirmation Modals & Non-Destructive Cleanup
- **Clean & Recycle Selection**: Displays a pre-flight summary of item count and total space to reclaim, routing all deletions safely to the **Windows Recycle Bin** (`SHFileOperationW` with `FOF_ALLOWUNDO`).
- **Offload Selection via Junction**: Displays exact `C:` source → target NTFS destination path mappings and confirms rollback logging to `junction_ledger.json`.
- **OneDrive Cloud Guardrail**: Skips OneDrive/cloud-only placeholder attributes so scans never trigger unwanted cloud downloads.

### 6. Built-In GitHub Auto-Updater (with Bundled `certifi` CA Store)
- Checks `R4veZer0/RootSweep` Releases using an explicit `ssl.create_default_context(cafile=certifi.where())` context with bundled `cacert.pem` so update checks and 1-click installs work reliably on fresh Windows client PCs.

---

## Installation & Updating

1. Go to the [**Releases**](https://github.com/R4veZer0/RootSweep/releases/latest) page and download **`RootSweep_Setup.exe`**.
2. Run **`RootSweep_Setup.exe`**:
   - **New Users**: Installs RootSweep v1.0.0 and creates Desktop & Start Menu shortcuts.
   - **Existing Users**: Automatically detects your existing installation and upgrades it in-place while preserving `junction_ledger.json`.

---

## Building from Source (Developers)

Requirements: Windows 10/11, Python 3.11+, `pyinstaller`, `pywebview`, `certifi`, and Inno Setup 6.

```powershell
# Run directly in development mode
python app.py

# Build standalone desktop app + official Windows Installer (RootSweep_Setup.exe)
python build_release.py
```

---

## Safety & Privacy
- **100% Local & Offline**: RootSweep runs entirely on your machine. No telemetry, file lists, or analytics ever leave your PC (the only optional network call is checking GitHub Releases for updates).
- **Hardcoded OS Guardrails**: Core system roots (`C:\Windows`, `C:\Program Files`, `C:\Users`, top-level `AppData`) are strictly protected and cannot be deleted or relocated.
