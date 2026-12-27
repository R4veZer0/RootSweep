<div align="center">

# RootSweep

**When your `C:` drive is maxed out—even after you've uninstalled everything you can.**

Free, open-source Windows 10/11 storage cleaner and **NTFS Directory Junction** offloader built to reclaim gigabytes from hidden app leftovers, shader caches, orphaned installers, and heavy AI/media folders—without breaking the apps or games that use them.

[![Latest Release](https://img.shields.io/github/v/release/R4veZer0/RootSweep?style=flat-square&label=release&color=10b981&cacheSeconds=300)](https://github.com/R4veZer0/RootSweep/releases/latest)
[![Total Downloads](https://img.shields.io/github/downloads/R4veZer0/RootSweep/total?style=flat-square&label=downloads&color=3b82f6&cacheSeconds=300)](https://github.com/R4veZer0/RootSweep/releases)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011%20(64--bit)-0078D4?style=flat-square&logo=windows&logoColor=white)](#installation--updating)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#building-from-source)

[Features](#key-features) • [How Offloading Works](#how-directory-junction-offloading-works) • [Safety Guardrails](#safety-guardrails--privacy) • [Install](#installation--updating) • [Quick Start](#quick-start) • [Build from Source](#building-from-source) • [FAQ](#faq--troubleshooting)

</div>

---

## Why RootSweep?

Traditional disk cleaners focus on small browser cookies and temp logs while leaving the multi-gigabyte culprits untouched—or worse, offering only deletion. RootSweep targets modern Windows workloads and adds transparent storage offloading alongside non-destructive cleanup.

| Capability | Typical Legacy Cleaners | RootSweep v1.0.0 |
| :--- | :--- | :--- |
| **Heavy folder handling** | Delete only (forces redownloads) | **Recycle OR offload via NTFS Junction (`mklink /J`)** |
| **Modern workloads** | Focuses on browser temp files | Targets **AI models** (`HuggingFace`, `Ollama`, `CUDA`, `PyTorch`), game caches, mod staging, orphaned installers & dormant media |
| **Visual discovery** | Flat text lists | **Category-coded Treemap + Diagnostic Table + Slide-Over Inspector** |
| **Rollback & visibility** | Hard to track what changed | **Persistent `junction_ledger.json`** with live health checks & 1-click restore |
| **Locked file handling** | Generic "file in use" failure | Native **Restart Manager (`rstrtmgr.dll`)** lock lookup + Force Unblock |
| **Game save safety** | Minimal or manual exclusions | **Shallow save-game heuristics** covering Telltale, modern engines & emulators |
| **OneDrive placeholders** | Can trigger unwanted downloads | **Cloud-only placeholder guardrail** skips online-only files |
| **Telemetry / upsells** | Often ad-supported or bundled | **Local & offline** (no telemetry; optional GitHub update check only) |

---

## Key Features

### 1. Flexible Dual-Drive NTFS Pipeline & Live Projections
* **Source (`C:`) Capacity Ring Gauge:** Real-time ring gauge tracking used/free space plus projected space reclaimed by your current selection.
* **Writable NTFS Target Selector:** Queries mounted Windows volumes (`GetVolumeInformationW`) and lists writable NTFS secondary drives (`D:`, `E:`, external SSDs, etc.) with volume labels, filesystem info, and free capacity.
* **Live Projected Free Space:** Toggling checkboxes updates projected `C:` space freed and target-drive intake meters before anything is moved.
* **Custom Offload Paths:** Choose or browse your default offload root folder per target volume via **Custom Paths / Advanced Mounts**.
* **External Drive Offline Watchdog:** Gracefully flags disconnected USB/external drives with an inline `Target Drive Offline` status in the pipeline header and **Relocated Links** tab instead of throwing unhandled I/O exceptions.

### 2. Three-Pane 4K Orchestrator Workspace
* **35% Visual Treemap Canvas (`<100 ms` engine):** Interactive binary-split treemap with **`[Split]`**, **`[Expand]`**, and **`[Hide]`** modes, rich hover tooltips, automatic label suppression below `60×40 px`, and two-way highlight sync with the table:
  * **Purple (`#a855f7`):** AI models (`HuggingFace`, `Ollama`, `CUDA`, `PyTorch`), dev caches, and orphaned app leftovers.
  * **Orange (`#f97316`):** Games and mod staging (`Steam`, `Vortex`).
  * **Blue (`#3b82f6`):** Media captures, large dormant files, and duplicates.
  * **Green (`#22c55e`):** Temp folders and safe quick-clean caches.
* **40% / 65% Diagnostic Table:** Searchable, sortable findings list with inline status badges and actions. Collapsing the Inspector Drawer expands the table smoothly to 65% width for longer paths and reasons.
* **25% Slide-Over Inspector Drawer (`380px` → `550px` on 4K):** Closes cleanly with **`[✕]`** or **`Escape`**. Displays the full path, one-click Explorer reveal, Save Guard status, plain-English diagnostic reasoning, inline media preview, interactive subfolder drill-down, live Restart Manager (`rstrtmgr.dll`) lock check with **Force Unblock**, and direct action buttons.
* **Native 4K High-DPI Scaling:** Enables Windows Per-Monitor V2 DPI awareness (`SetProcessDpiAwarenessContext(-4)`) on startup for sharp rendering across 1080p, 1440p, and 4K displays.
* **Streamlined Telemetry & Dual-Action Bottom Bar:** Displays *Potential Recovery*, *Safe Quick-Clean*, and *Windows Recycle Bin* metrics alongside dedicated **Clean & Recycle Selection** and **Offload Selection via Junction** batch buttons.

### 3. Zero-Breakage Directory Junction Offloads (`mklink /J`) & Rollback Ledger
* Move bulky folders off `C:` onto any writable NTFS drive while leaving a transparent Windows Directory Junction at the original path so existing launchers, scripts, and AI tools continue reading the files normally.
* Every relocation is recorded in **`junction_ledger.json`** and surfaced in the **Relocated Links (`C: → D:`)** tab with live link status, space saved on `C:`, and a one-click **Restore Back to C:** action (verifies free space on `C:`, removes the reparse point, moves files back with automatic junction rollback if interrupted, and cleans up the target copy).

### 4. Built-In GitHub Auto-Updater (Bundled `certifi` CA Store)
* Checks GitHub Releases using an explicit TLS/SSL context loaded with `certifi`'s bundled `cacert.pem`, avoiding `CERTIFICATE_VERIFY_FAILED` errors on fresh Windows machines without pre-cached GitHub intermediate certificates.
* Downloads **`RootSweep_Setup.exe`** and upgrades existing installs in place.

---

## How Directory Junction Offloading Works

```text
  Before Offload                              After Offload (RootSweep)
  ──────────────────────────────              ──────────────────────────────────────────
  C:\Users\You\.cache\huggingface (5.8 GB)    C:\Users\You\.cache\huggingface
    └── eats space on C:                        └── [Directory Junction] ───┐
                                                                            ▼
                                              D:\C_Drive_Relocated\huggingface (5.8 GB)
                                                └── actual files live here; apps keep
                                                    working at the original C: path!
```

Change your mind later? Open the **Relocated Links** tab and click **Restore Back to C:** to reverse the move safely.

---

## Safety Guardrails & Privacy

* **Multi-Threaded Parallel Scanner (`ThreadPoolExecutor`):** Keeps directory sizing and heuristics fast (~0.6 s typical scan time on tested SSD systems) without freezing the UI.
* **Pre-Flight Confirmation Modals:**
  * **Clean & Recycle Selection** summarizes item count and total size and routes deletions to the Windows Recycle Bin (never silent permanent deletion).
  * **Offload Selection via Junction** lists exact source → target path mappings and confirms rollback entries will be saved to `junction_ledger.json`.
* **Expanded Save-Game Heuristic Guardrail:** Shallowly scans candidate folders (`max depth <= 2`) for save signatures. Matching folders are badged **`Contains Game Saves`**, elevated to **Caution**, and excluded from auto-selection:

| Category | Protected Signatures |
| :--- | :--- |
| **Exact Filenames** | `prefs.prop`, `sync.dat`, `savedata.bin`, `metadata.9.json` |
| **PC & Modern Engines** | `*.sav`, `*.save`, `*.slot`, `*.asav` (Unreal Engine), `*.sl2`, `*.sl3`, `*.co2` (FromSoftware), `*.ess`, `*.fos`, `*.lsx` |
| **Emulators** | `*.srm`, `*.state*`, `*.savestate`, `*.mcd`, `*.mcr`, `*.gci`, `*.ps2` |
| **Filename Patterns** | `*.dlog`, `*.save.bak`, `*.sav.bak`, `save_*`, `savedata*`, `savegame*` |
| **Folder Path Tokens** | `telltale games`, `saved games`, `savegames`, `savedata`, `saves`, `\remote\` |

* **OneDrive Cloud Guardrail:** Skips OneDrive cloud-only placeholder attributes during scans so RootSweep does not trigger unwanted cloud downloads.
* **Windows Restart Manager (`rstrtmgr.dll`) Lock Inspector:** Identifies which running executable and PID hold open locks on a folder or cache before moving/cleaning, with one-click **Close Locking App(s) & Unlock**.
* **Hardcoded OS Guardrails:** Protects critical Windows system directories and core application locations from modification.
* **Local & Private:** RootSweep runs locally on your machine with no telemetry, analytics, or tracking. The only optional network request is checking GitHub Releases when you click **Check for Updates**.

---

## Installation & Updating

### Download Installer
1. Go to the [Latest Release (`v1.0.0`)](https://github.com/R4veZer0/RootSweep/releases/latest) page and download **`RootSweep_Setup.exe`**.
2. Run **`RootSweep_Setup.exe`**:
   * **New users:** Installs RootSweep cleanly with Desktop / Start Menu shortcuts.
   * **Existing `v0.5.0-beta` users:** Upgrades in place while preserving your `junction_ledger.json` records.
   * **Existing `v0.4.0` users:** Run `RootSweep_Setup.exe` manually once to move past the older updater's SSL certificate error; future updates use the bundled `certifi` TLS store.

### System Requirements
* Windows 10 or Windows 11 (64-bit)
* A secondary writable **NTFS** drive or partition *(optional — required only for Directory Junction offloading)*
* Administrator elevation may be requested for certain junction or locked-process operations

---

## Quick Start

1. **Launch & Scan:** Open RootSweep and run a scan of `C:`.
2. **Pick a Target Drive:** Select your preferred writable NTFS drive (e.g., `D:`) in the top pipeline dropdown if you plan to offload folders.
3. **Triage Visually:** Click large blocks on the Treemap or rows in the table to open the **Inspector Drawer**, verify safety notes, check for save-game badges, and run **Check Process Locks** if needed.
4. **Review & Confirm:** Select items and click either **Clean & Recycle Selection** or **Offload Selection via Junction**; confirm the summary in the pre-flight modal.
5. **Manage Relocations Anytime:** Check active junctions, disconnected-drive warnings, and 1-click restores inside the **Relocated Links** tab.

---

## Building from Source

### Prerequisites
* Windows 10 / 11 (64-bit)
* Python 3.11+
* `pywebview`, `pyinstaller`, `certifi`
* Inno Setup 6 *(for building `RootSweep_Setup.exe`)*

```powershell
# Run directly from source
python app.py

# Build standalone desktop app + Windows installer (RootSweep_Setup.exe)
python build_release.py
```

### Repository Structure

| File / Folder | Purpose |
| :--- | :--- |
| `app.py` | Main desktop entry point, `pywebview` bridge, update checker & SSL context |
| `scanner.py` | Multi-threaded `C:` scanner, categorization, save-game & OneDrive guardrails |
| `junction_ledger.py` | Directory Junction creation, `junction_ledger.json` tracking & safe rollback |
| `lock_detector.py` | Native Windows Restart Manager (`rstrtmgr.dll`) handle/lock inspector |
| `static/` | Frontend UI workspace (pipeline, Treemap, diagnostic table, Inspector Drawer) |
| `version.py` | Shared semantic version metadata |
| `generate_icon.py` | Application icon generator |
| `build_release.py` | PyInstaller + release build pipeline |
| `setup.iss` | Inno Setup 6 installer configuration |
| `RELEASE_NOTES_v1.0.0.md` | Detailed `v1.0.0` changelog and upgrade notes |

---

## FAQ & Troubleshooting

<details>
<summary><strong>What happens if I unplug my external NTFS offload drive?</strong></summary>
RootSweep's External Target Drive Offline Watchdog detects missing volumes and displays an inline <code>Target Drive Offline</code> warning instead of crashing. Reconnect the drive to access or restore your offloaded folders. Note that apps pointing to a junction on an unplugged drive won't be able to read those files until the drive is reconnected.
</details>

<details>
<summary><strong>Can I undo a folder offload?</strong></summary>
Yes. Open the <strong>Relocated Links (C: → D:)</strong> tab and click <strong>Restore Back to C:</strong>. RootSweep checks available free space on <code>C:</code>, removes the junction, copies the data back (with rollback safety if interrupted), and removes the offloaded copy once complete.
</details>

<details>
<summary><strong>Why did v0.4.0 show <code>SSL: CERTIFICATE_VERIFY_FAILED</code> when checking for updates?</strong></summary>
Earlier standalone builds relied on default system CA lookup without bundling certificates. Starting in <code>v1.0.0</code>, RootSweep bundles <code>certifi</code> and builds an explicit verified SSL context for GitHub API requests. Install <code>v1.0.0</code> manually once to upgrade past that error.
</details>

<details>
<summary><strong>Does RootSweep permanently delete my files?</strong></summary>
No. Cleanup actions route selected items to the <strong>Windows Recycle Bin</strong> after showing a pre-flight confirmation modal, so you can restore files if needed.
</details>

---

## Releases, Feedback & Author

* **Changelog:** [`RELEASE_NOTES_v1.0.0.md`](RELEASE_NOTES_v1.0.0.md)
* **All Releases:** [GitHub Releases](https://github.com/R4veZer0/RootSweep/releases)
* **Bug Reports & Feature Ideas:** [GitHub Issues](https://github.com/R4veZer0/RootSweep/issues)
* **Maintainer:** [@R4veZer0](https://github.com/R4veZer0)
