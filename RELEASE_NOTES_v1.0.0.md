# RootSweep v1.0.0 — Active Storage & NTFS Pipeline Orchestrator

**RootSweep v1.0.0** is the first stable production release of RootSweep, introducing the **Windows 11 Fluent 2** Active Storage & NTFS Pipeline Orchestrator UI, native **4K Per-Monitor V2 High-DPI** scaling, a 3-pane workspace (**35% Visual Treemap Canvas / 40% Diagnostic Table / 25% Inspector Drawer**), expanded **Save-Game Guardrails**, **Pre-Flight Confirmation Modals**, an **External Target Drive Offline Watchdog**, and a **bundled Mozilla CA Certificate Store (`certifi`)** fixing the GitHub auto-updater SSL error for `v0.4.0` upgraders.

---

## 🛠️ Important Fix for v0.4.0 Upgraders
- **GitHub Auto-Updater SSL Fix**: Resolved `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate` on fresh Windows machines by bundling `certifi` (`cacert.pem`) inside `RootSweep_Setup.exe` and passing an explicit `ssl.create_default_context(cafile=certifi.where())` context to `urllib.request.urlopen`, alongside strict SemVer comparison (`0.4.0` → `0.5.0-beta` → `1.0.0`).
  *(If you are upgrading from `v0.4.0` and encounter the SSL error in the old updater, download and run `RootSweep_Setup.exe` directly from this release—it upgrades your existing install in-place while preserving `junction_ledger.json`.)*

---

## ✨ What's New in v1.0.0

### 1. Windows 11 Fluent 2 Visual Redesign & 4K High-DPI Polish
- **Dual-Drive NTFS Pipeline Header**: Features a glowing SVG Circular Capacity Ring Gauge on `Source (C:)`, a dotted animated `Directory Junctions & Offloads` bridge, a multi-drive writable NTFS selector (`D:\`, `E:\`, etc.), and a live **Projections** column (`C: +Selected` vs. `Target -Relocated`).
- **Three-Banner Telemetry Strip**: High-contrast banners for **Potential Recovery**, **Safe Quick-Clean Cache** (`Auto-Mark` / `Unmark`), and **Windows Recycle Bin** (`Open` / `Empty`).
- **4K Per-Monitor V2 High-DPI**: Enables `SetProcessDpiAwarenessContext(-4)` on startup for crisp rendering across 150%–250% scaling.

### 2. Three-Pane Orchestrator Workspace (`35% / 40% / 25%`)
- **35% Visual Treemap Canvas**: Sub-100ms rounded gradient blocks with category-coded colors (Purple for AI & App Leftovers, Orange for Games & Mod Staging, Blue for Media & Large Files, Green for Temp & Caches), hover tooltips, and automatic text suppression on blocks smaller than `60x40px`.
- **40% / 65% Diagnostic Table**: Streamlined `Storage Hogs` table with inline gold **`Relocate to D:`** buttons and **`Inspect`** actions. Closing the Inspector Drawer via `[✕]` or `Escape` expands the table cleanly to `65%`.
- **25% Slide-Over Inspector Drawer**: Displays full path + 1-click Explorer reveal, **Save Guard** status, plain-English safety explanation, interactive subfolder drill-down, live `rstrtmgr.dll` **Process Locks check** with **Force Unblock**, and direct action buttons.

### 3. Expanded Save-Game Heuristic Guardrail (`max_depth <= 2`)
- Protects story choices, modern game engines, and emulator saves without slowing down the sub-second scanner:
  - **Exact Filenames**: `prefs.prop`, `sync.dat`, `savedata.bin`, `metadata.9.json`
  - **Extensions**: `*.asav` (Unreal Engine), `*.sl3`, `*.co2` (FromSoftware), `*.srm`, `*.state*`, `*.savestate`, `*.mcd`, `*.mcr`, `*.gci`, `*.ps2` (Emulators), `*.sav`, `*.save`, `*.slot`
  - **Filename Patterns**: `*.dlog`, `*.save.bak`, `*.sav.bak`, `save_*`, `savedata*`, `savegame*`
  - **Folder Path Tokens**: `telltale games`, `saved games`, `savegames`, `savedata`, `saves`, `\remote\`
- Matching folders are flagged with **`💾 Contains Game Saves`** (`Caution`) and excluded from auto-selection.

### 4. Pre-Flight Confirmation Modals & External Drive Offline Watchdog
- **Pre-Flight Clean Modal**: Summarizes item count and total space to reclaim, confirming files are routed safely to the **Windows Recycle Bin** (`[Confirm Clean]` / `[Cancel]`).
- **Pre-Flight Offload Modal**: Lists selected folders, `C:` source paths, and target NTFS destination paths, confirming rollback entries are logged to `junction_ledger.json` (`[Confirm Offload]` / `[Cancel]`).
- **External Target Drive Offline Watchdog**: Gracefully handles disconnected external USB drives with an inline **`⚠️ Target Drive Offline`** badge in both the pipeline header and the `Relocated Links` tab.
