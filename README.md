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
* **35% Visual Treemap Canvas (`<100 ms` engine):** Interactive squarified map with **`[Split]`**, **`[Expand]`**, and **`[Hide]`** modes, rich hover tooltips, automatic label suppression below `60×40 px`, and two-way highlight sync with the table:
  * **Purple (`#a855f7`):** AI models (`HuggingFace`, `Ollama`, `CUDA`, `PyTorch`), dev caches, and orphaned app leftovers.
  * **Blue (`#3b82f6`):** Media captures, games, mod staging (`Steam`, `Vortex`), large dormant files, and duplicates.
  * **Green (`#10b981`):** Temp folders and safe quick-clean caches.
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
                                              D:\RootSweep_Offload\huggingface (5.8 GB)
                                                └── actual files live here; apps keep
                                                    working at the original C: path!
