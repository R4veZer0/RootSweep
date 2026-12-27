const state = {
  scanData: null,
  activeCategory: "all",
  searchQuery: "",
  safetyFilter: "all",
  sortBy: "size_desc",
  selectedIds: new Set(),
  skippedLockedPaths: new Set(),
  hasInitialAutoSelected: false,
  expandedPaths: new Map(),
  relocateTargetItem: null,
  relocateBatchItems: [],
  inspectedItemId: null,
  selectedTargetDrive: null, // e.g. "D:\\"
  defaultOffloadRoot: "D:\\C_Drive_Relocated",
  treemapMode: "split", // "split" | "expanded" | "collapsed"
  treemapRects: [],
  hoveredTreemapId: null,
};

function getActiveTargetDrive() {
  if (!state.scanData) return null;
  const list = state.scanData.target_drives || [];
  if (list.length === 0) return null;
  if (state.selectedTargetDrive) {
    const found = list.find((d) => d.drive === state.selectedTargetDrive);
    if (found) return found;
  }
  state.selectedTargetDrive = list[0].drive;
  return list[0];
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let i = 0;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return i === 0 ? `${Math.round(val)} B` : `${val.toFixed(1)} ${units[i]}`;
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(message) {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4500);
}

async function runScan() {
  const minMb = document.getElementById("minSizeSelect").value;
  const dormantDays = document.getElementById("dormantDaysSelect").value;
  const rescanBtn = document.getElementById("rescanBtn");

  document.getElementById("loadingState").classList.remove("hidden");
  const splitWorkspace = document.getElementById("splitWorkspace");
  if (splitWorkspace) splitWorkspace.classList.add("hidden");
  document.getElementById("insightsWrap").classList.add("hidden");
  const junctionsWrap = document.getElementById("junctionsWrap");
  if (junctionsWrap) junctionsWrap.classList.add("hidden");
  rescanBtn.disabled = true;

  const pctEl = document.getElementById("scanPercentText");
  const stageEl = document.getElementById("scanStageTitle");
  const fillEl = document.getElementById("scanProgressBarFill");
  const detailEl = document.getElementById("scanDetailText");

  if (pctEl) pctEl.textContent = "5%";
  if (fillEl) fillEl.style.width = "5%";
  if (stageEl) stageEl.textContent = "Starting C: Drive Analysis...";
  if (detailEl) detailEl.textContent = "Checking drive capacity & Windows Registry...";

  // Poll /api/progress every 150ms while scan is running
  const progressTimer = setInterval(async () => {
    try {
      const pRes = await fetch("/api/progress");
      const pJson = await pRes.json();
      if (pJson.ok && pJson.progress) {
        const p = pJson.progress;
        if (pctEl) pctEl.textContent = `${p.percent}%`;
        if (fillEl) fillEl.style.width = `${Math.max(5, p.percent)}%`;
        if (stageEl && p.stage) stageEl.textContent = p.stage;
        if (detailEl && p.detail) detailEl.textContent = p.detail;
      }
    } catch (_) {}
  }, 150);

  try {
    const res = await fetch(`/api/scan?min_mb=${minMb}&dormant_days=${dormantDays}`);
    const json = await res.json();
    if (!json.ok) throw new Error(json.error || "Scan failed");

    if (pctEl) pctEl.textContent = "100%";
    if (fillEl) fillEl.style.width = "100%";

    state.scanData = json.data;
    state.selectedIds.clear();
    state.expandedPaths.clear();

    // Only auto-select safe caches on initial load (never auto-select folders containing game saves!)
    if (!state.hasInitialAutoSelected) {
      state.hasInitialAutoSelected = true;
      for (const item of state.scanData.items) {
        if (
          item.safety === "safe" &&
          !item.has_saves &&
          (item.category === "space_hogs" || item.category === "duplicates") &&
          !state.skippedLockedPaths.has(item.path)
        ) {
          state.selectedIds.add(item.id);
        }
      }
    }

    updateOverviewUI();
    renderMainView();
    if (!state.inspectedItemId && state.scanData.items && state.scanData.items.length > 0) {
      openInspectorDrawer(state.scanData.items[0]);
    }
    showToast(
      `Scan finished in ${state.scanData.scan_time_sec}s — found ${state.scanData.summary.total_reclaimable_fmt}`
    );
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    clearInterval(progressTimer);
    document.getElementById("loadingState").classList.add("hidden");
    rescanBtn.disabled = false;
  }
}

function updateOverviewUI() {
  if (!state.scanData) return;
  const { drive, summary, items, system_insights, recycle_bin, app_version, target_drives, junctions } =
    state.scanData;

  if (app_version) {
    const vBadge = document.getElementById("appVersionBadge");
    if (vBadge) vBadge.textContent = `v${app_version}`;
  }

  // 1A. Source Card: Local Disk (C:)
  if (drive && !drive.error) {
    document.getElementById("driveUsageTitle").textContent =
      `${drive.free_fmt} Free of ${drive.total_fmt}`;
    const pctSubEl = document.getElementById("driveUsedPctSub");
    if (pctSubEl) {
      pctSubEl.textContent = `${Math.round(drive.used_percent || 0)}% Full`;
    }
    const badge = document.getElementById("driveStatusBadge");
    badge.textContent =
      drive.status === "critical" ? "Almost Full" : drive.status === "warning" ? "Tight Space" : "Healthy";
    badge.className = `status-pill ${drive.status}`;

    document.getElementById("driveUsedText").textContent = drive.used_fmt;
    document.getElementById("driveFreeText").textContent = drive.free_fmt;
  }

  // 1B. Center Connector: Directory Junction & Offloads + Offline Watchdog
  const activeJunctions = junctions || [];
  const totalOffloadedBytes = activeJunctions.reduce((acc, j) => acc + (j.size_bytes || 0), 0);
  const pipeCountEl = document.getElementById("pipelineActiveCount");
  const pipeSavedEl = document.getElementById("pipelineSavedSize");
  const offlineWatchdogEl = document.getElementById("pipelineOfflineWatchdog");
  if (pipeCountEl) {
    pipeCountEl.textContent = `${activeJunctions.length} Link${activeJunctions.length === 1 ? "" : "s"}`;
  }
  if (pipeSavedEl) {
    pipeSavedEl.textContent = `${formatBytes(totalOffloadedBytes)} Saved`;
  }
  const hasOfflineJunctionDrive = activeJunctions.some(
    (j) => j.status === "offline" || j.target_drive_offline === true
  );
  if (offlineWatchdogEl) {
    if (hasOfflineJunctionDrive) {
      offlineWatchdogEl.classList.remove("hidden");
    } else {
      offlineWatchdogEl.classList.add("hidden");
    }
  }
  const healthPillEl = document.getElementById("junctionTabHealthDot");
  const healthTextEl = document.getElementById("junctionTabHealthText");
  if (healthPillEl && healthTextEl) {
    if (hasOfflineJunctionDrive) {
      healthPillEl.classList.add("offline");
      healthTextEl.textContent = "⚠️ Target Drive Offline";
    } else {
      healthPillEl.classList.remove("offline");
      healthTextEl.textContent = "Healthy";
    }
  }

  // 1C. Right Card: Writable NTFS Target Drive Dropdown + Meter
  const targetList = target_drives || [];
  const targetSelect = document.getElementById("targetDriveSelect");
  if (targetSelect) {
    if (targetList.length > 0) {
      if (!state.selectedTargetDrive || !targetList.some((d) => d.drive === state.selectedTargetDrive)) {
        state.selectedTargetDrive = targetList[0].drive;
      }
      targetSelect.innerHTML = targetList
        .map(
          (d) =>
            `<option value="${escapeHtml(d.drive)}" ${
              d.drive === state.selectedTargetDrive ? "selected" : ""
            }>${escapeHtml(d.letter || d.drive.replace("\\", ""))} • ${escapeHtml(
              d.label || "NTFS Disk"
            )} (${escapeHtml(d.filesystem || "NTFS")} — ${escapeHtml(d.free_fmt)} Free)</option>`
        )
        .join("");
      targetSelect.disabled = false;
    } else {
      targetSelect.innerHTML = `<option value="">No Writable NTFS Secondary Drive</option>`;
      targetSelect.disabled = true;
    }
  }

  renderTargetDriveCard();

  // Summary KPI Strip
  document.getElementById("totalFoundSize").textContent = summary.total_reclaimable_fmt;
  document.getElementById("totalFoundCount").textContent = summary.total_items;
  document.getElementById("safeFoundSize").textContent = summary.safe_reclaimable_fmt;

  if (recycle_bin) {
    document.getElementById("recycleBinSize").textContent = recycle_bin.size_fmt || "0 B";
    document.getElementById("recycleBinCount").textContent = `(${recycle_bin.item_count || 0} items)`;
  }

  document.getElementById("badgeAll").textContent = items.length;
  document.getElementById("badgeGames").textContent = summary.counts.games_mods || 0;
  document.getElementById("badgeOrphans").textContent = summary.counts.orphaned_leftovers || 0;
  document.getElementById("badgeHogs").textContent = summary.counts.space_hogs || 0;
  document.getElementById("badgeLarge").textContent = summary.counts.large_dormant || 0;
  document.getElementById("badgeDuplicates").textContent = summary.counts.duplicates || 0;
  const badgeJunctions = document.getElementById("badgeJunctions");
  if (badgeJunctions) {
    badgeJunctions.textContent = activeJunctions.length;
  }
  document.getElementById("badgeInsights").textContent = (system_insights || []).length;

  updateSelectionDock();
}

function renderTargetDriveCard() {
  const primaryTarget = getActiveTargetDrive();
  const targetTitleEl = document.getElementById("targetDriveTitle");
  const targetUsedPctSubEl = document.getElementById("targetDriveUsedPctSub");
  const targetBadgeEl = document.getElementById("targetDriveBadge");
  const targetEyebrowEl = document.getElementById("targetDriveEyebrow");
  const targetBarEl = document.getElementById("targetDriveUsedBar");
  const targetFreeEl = document.getElementById("targetDriveFreeText");
  const targetTotalEl = document.getElementById("targetDriveTotalText");
  const projTargetLetterEl = document.getElementById("projTargetLetter");
  const projTargetFreeLabelEl = document.getElementById("projTargetFreeLabel");

  if (primaryTarget) {
    const letter = primaryTarget.letter || primaryTarget.drive.replace("\\", "");
    const labelUpper = (primaryTarget.label || "TARGET DISK").toUpperCase();
    const fsUpper = (primaryTarget.filesystem || "NTFS").toUpperCase();
    if (targetEyebrowEl) {
      targetEyebrowEl.textContent = `TARGET — ${labelUpper} (${letter}) (${fsUpper})`;
    }
    if (targetTitleEl) {
      targetTitleEl.textContent = `${primaryTarget.free_fmt} Free of ${primaryTarget.total_fmt || "--"}`;
    }
    if (targetUsedPctSubEl) {
      targetUsedPctSubEl.textContent = `${primaryTarget.used_percent || 0}% Used`;
    }
    if (targetBadgeEl) {
      targetBadgeEl.textContent = `${fsUpper} Writable`;
      targetBadgeEl.className = "status-pill healthy";
    }
    if (targetBarEl) {
      targetBarEl.style.width = `${primaryTarget.used_percent || 10}%`;
    }
    if (targetFreeEl) targetFreeEl.textContent = primaryTarget.free_fmt;
    if (targetTotalEl) targetTotalEl.textContent = primaryTarget.total_fmt || "--";
    if (projTargetLetterEl) projTargetLetterEl.textContent = `${letter}`;
    if (projTargetFreeLabelEl) projTargetFreeLabelEl.textContent = `${letter}`;

    const mountInput = document.getElementById("defaultPipelinePathInput");
    if (mountInput && !mountInput.dataset.userEdited) {
      state.defaultOffloadRoot = `${letter}\\C_Drive_Relocated`;
      mountInput.value = state.defaultOffloadRoot;
    }

    const offloadBtnText = document.getElementById("offloadBtnText");
    if (offloadBtnText) {
      offloadBtnText.textContent = `Offload Selection to ${letter} via Junction`;
    }
    const drawerRelocateBtn = document.getElementById("drawerRelocateBtn");
    if (drawerRelocateBtn) {
      drawerRelocateBtn.textContent = `Relocate to ${letter} via Junction`;
    }
  } else {
    if (targetEyebrowEl) targetEyebrowEl.textContent = "TARGET — SECONDARY DRIVE (OFFLINE)";
    if (targetTitleEl) targetTitleEl.textContent = "No Secondary NTFS Drive Connected";
    if (targetUsedPctSubEl) targetUsedPctSubEl.textContent = "Connect an external or secondary NTFS volume";
    if (targetBadgeEl) {
      targetBadgeEl.textContent = "⚠️ Target Drive Offline";
      targetBadgeEl.className = "status-pill warning";
    }
    if (targetBarEl) targetBarEl.style.width = "0%";
    if (targetFreeEl) targetFreeEl.textContent = "0 B";
    if (targetTotalEl) targetTotalEl.textContent = "0 B";
  }
}

function getFilteredItems() {
  if (!state.scanData) return [];
  let list = state.scanData.items.slice();

  if (
    state.activeCategory !== "all" &&
    state.activeCategory !== "system_insights" &&
    state.activeCategory !== "junctions"
  ) {
    list = list.filter((x) => x.category === state.activeCategory);
  }

  if (state.safetyFilter !== "all") {
    list = list.filter((x) => x.safety === state.safetyFilter);
  }

  if (state.searchQuery.trim() !== "") {
    const q = state.searchQuery.toLowerCase();
    list = list.filter(
      (x) =>
        x.name.toLowerCase().includes(q) ||
        x.path.toLowerCase().includes(q) ||
        x.subcategory.toLowerCase().includes(q) ||
        x.reason.toLowerCase().includes(q)
    );
  }

  if (state.sortBy === "size_desc") {
    list.sort((a, b) => b.size_bytes - a.size_bytes);
  } else if (state.sortBy === "days_desc") {
    list.sort((a, b) => b.days_inactive - a.days_inactive || b.size_bytes - a.size_bytes);
  } else if (state.sortBy === "name_asc") {
    list.sort((a, b) => a.name.localeCompare(b.name));
  }

  return list;
}

// ============================================================================
// 2. VISUAL TREEMAP CANVAS (<100ms Binary-Split / Squarified Layout)
// ============================================================================
function computeBinaryTreemap(items, x, y, w, h, outRects) {
  if (!items || items.length === 0 || w <= 2 || h <= 2) return;
  if (items.length === 1) {
    outRects.push({ item: items[0], x, y, w, h });
    return;
  }

  const total = items.reduce((acc, it) => acc + Math.max(1, it.size_bytes), 0);
  if (total <= 0) return;

  let half = 0;
  let splitIdx = 0;
  for (let i = 0; i < items.length; i++) {
    half += Math.max(1, items[i].size_bytes);
    if (half >= total / 2) {
      splitIdx = Math.max(1, i + 1);
      break;
    }
  }
  if (splitIdx >= items.length) splitIdx = items.length - 1;

  const leftItems = items.slice(0, splitIdx);
  const rightItems = items.slice(splitIdx);
  const leftSum = leftItems.reduce((acc, it) => acc + Math.max(1, it.size_bytes), 0);
  const ratio = Math.max(0.12, Math.min(0.88, leftSum / total));

  if (w >= h) {
    const leftW = Math.floor(w * ratio);
    computeBinaryTreemap(leftItems, x, y, leftW, h, outRects);
    computeBinaryTreemap(rightItems, x + leftW, y, w - leftW, h, outRects);
  } else {
    const topH = Math.floor(h * ratio);
    computeBinaryTreemap(leftItems, x, y, w, topH, outRects);
    computeBinaryTreemap(rightItems, x, y + topH, w, h - topH, outRects);
  }
}

function getTreemapCategoryColors(item, isHovered) {
  const hay = `${item.name} ${item.path} ${item.subcategory}`.toLowerCase();
  const isAiOrDevOrOrphan =
    item.category === "orphaned_leftovers" ||
    hay.includes("huggingface") ||
    hay.includes("ollama") ||
    hay.includes("torch") ||
    hay.includes("cuda") ||
    hay.includes("lm-studio") ||
    hay.includes("comfyui") ||
    hay.includes("anaconda") ||
    hay.includes("conda") ||
    hay.includes("pip") ||
    hay.includes("npm") ||
    hay.includes("pnpm") ||
    hay.includes("cargo") ||
    hay.includes("docker") ||
    hay.includes("antigravity") ||
    hay.includes("cursor");

  // 1. Purple Gradient for AI Models, Dev Packages & Orphaned App Leftovers
  if (isAiOrDevOrOrphan) {
    return {
      top: isHovered ? "#a855f7" : "#9333ea",
      bottom: isHovered ? "#7e22ce" : "#581c87",
      border: "#c084fc",
    };
  }

  // 2. Orange/Amber Gradient for Games & Mod Staging
  if (item.category === "games_mods" || hay.includes("steam") || hay.includes("vortex") || hay.includes("game")) {
    return {
      top: isHovered ? "#f97316" : "#ea580c",
      bottom: isHovered ? "#d97706" : "#b45309",
      border: "#fbbf24",
    };
  }

  // 3. Green Gradient for Temp & Safe Caches
  if (item.category === "space_hogs") {
    return {
      top: isHovered ? "#22c55e" : "#16a34a",
      bottom: isHovered ? "#15803d" : "#14532d",
      border: "#4ade80",
    };
  }

  // 4. Blue Gradient for Media, Large Dormant & Duplicate Files
  return {
    top: isHovered ? "#3b82f6" : "#2563eb",
    bottom: isHovered ? "#1d4ed8" : "#1e3a8a",
    border: "#60a5fa",
  };
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  const radius = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  if (ctx.roundRect) {
    ctx.roundRect(x, y, w, h, radius);
  } else {
    ctx.rect(x, y, w, h);
  }
}

function truncateCanvasText(ctx, text, maxWidth) {
  if (maxWidth <= 10) return "";
  if (ctx.measureText(text).width <= maxWidth) return text;
  let end = text.length;
  while (end > 1 && ctx.measureText(text.slice(0, end) + "…").width > maxWidth) {
    end--;
  }
  return end > 1 ? text.slice(0, end) + "…" : "";
}

function renderTreemap(filteredItems) {
  if (state.treemapMode === "collapsed") return;

  const t0 = performance.now();
  const canvas = document.getElementById("treemapCanvas");
  const perfEl = document.getElementById("treemapRenderPerf");
  if (!canvas) return;

  const dpr = window.devicePixelRatio || 1;
  const cssWidth = canvas.clientWidth || 480;
  const cssHeight = canvas.clientHeight || 465;
  if (canvas.width !== Math.floor(cssWidth * dpr) || canvas.height !== Math.floor(cssHeight * dpr)) {
    canvas.width = Math.floor(cssWidth * dpr);
    canvas.height = Math.floor(cssHeight * dpr);
  }

  const ctx = canvas.getContext("2d");
  ctx.save();
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, cssWidth, cssHeight);

  const topItems = (filteredItems || [])
    .slice()
    .sort((a, b) => b.size_bytes - a.size_bytes)
    .slice(0, 32);

  state.treemapRects = [];
  if (topItems.length === 0) {
    ctx.fillStyle = "#6b7280";
    ctx.font = "600 13px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("No matching items to visualize.", cssWidth / 2, cssHeight / 2);
    ctx.restore();
    if (perfEl) perfEl.textContent = "1ms";
    return;
  }

  computeBinaryTreemap(topItems, 4, 4, cssWidth - 8, cssHeight - 8, state.treemapRects);

  for (const r of state.treemapRects) {
    const { item, x, y, w, h } = r;
    const pad = 2.5;
    const bx = x + pad;
    const by = y + pad;
    const bw = Math.max(2, w - pad * 2);
    const bh = Math.max(2, h - pad * 2);

    const isSelected = state.selectedIds.has(item.id);
    const isHovered = state.hoveredTreemapId === item.id;
    const isInspected = state.inspectedItemId === item.id;

    const theme = getTreemapCategoryColors(item, isHovered);
    const grad = ctx.createLinearGradient(bx, by, bx, by + bh);
    grad.addColorStop(0, theme.top);
    grad.addColorStop(1, theme.bottom);

    drawRoundedRect(ctx, bx, by, bw, bh, 7);
    ctx.fillStyle = grad;
    ctx.fill();

    // Distinct glowing cyan border when row is selected in the table or inspected
    if (isInspected || isSelected) {
      ctx.save();
      ctx.shadowColor = "rgba(56, 189, 248, 0.75)";
      ctx.shadowBlur = isInspected ? 10 : 6;
      ctx.lineWidth = isInspected ? 2.8 : 2.2;
      ctx.strokeStyle = isInspected ? "#38bdf8" : "#e0f2fe";
      drawRoundedRect(ctx, bx, by, bw, bh, 7);
      ctx.stroke();
      ctx.restore();
    } else {
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(255, 255, 255, 0.18)";
      drawRoundedRect(ctx, bx, by, bw, bh, 7);
      ctx.stroke();
    }

    // Suppress label text inside any treemap block smaller than 60x40 pixels to eliminate overlapping/clipping
    if (bw >= 60 && bh >= 40) {
      ctx.save();
      drawRoundedRect(ctx, bx + 4, by + 3, bw - 8, bh - 6, 5);
      ctx.clip();

      const maxTextW = bw - 14;
      ctx.fillStyle = "#ffffff";
      ctx.font = "700 12px Segoe UI, sans-serif";
      ctx.textAlign = "left";
      const prefix = isSelected ? "✓ " : "";
      const titleLine = truncateCanvasText(ctx, prefix + item.name, maxTextW);
      if (titleLine) {
        ctx.fillText(titleLine, bx + 8, by + 18);
      }

      // Bottom-left dark translucent metadata card on large blocks (matches mockup!)
      if (bw >= 120 && bh >= 90) {
        const metaH = 38;
        const metaW = Math.min(bw - 14, 185);
        const mx = bx + 7;
        const my = by + bh - metaH - 7;
        drawRoundedRect(ctx, mx, my, metaW, metaH, 5);
        ctx.fillStyle = "rgba(11, 15, 23, 0.76)";
        ctx.fill();

        ctx.fillStyle = "#e2e8f0";
        ctx.font = "600 10px Segoe UI, sans-serif";
        const m1 = truncateCanvasText(ctx, `${item.size_fmt} • ${item.subcategory || item.category}`, metaW - 12);
        ctx.fillText(m1, mx + 6, my + 14);

        ctx.fillStyle = "#94a3b8";
        ctx.font = "500 9.5px ui-monospace, Consolas, monospace";
        const m2 = truncateCanvasText(ctx, item.name, metaW - 12);
        ctx.fillText(m2, mx + 6, my + 29);
      } else if (bh >= 44) {
        ctx.fillStyle = "rgba(255, 255, 255, 0.86)";
        ctx.font = "600 10.5px ui-monospace, Consolas, monospace";
        const sizeLine = truncateCanvasText(ctx, item.size_fmt, maxTextW);
        if (sizeLine) {
          ctx.fillText(sizeLine, bx + 8, by + 33);
        }
      }
      ctx.restore();
    }
  }

  ctx.restore();
  const elapsed = Math.max(1, Math.round(performance.now() - t0));
  if (perfEl) perfEl.textContent = `${elapsed}ms`;
}

// ============================================================================
// 3. SLIDE-OVER / DOCKED 25% INSPECTOR DRAWER
// ============================================================================
async function openInspectorDrawer(item) {
  if (!item) return;
  state.inspectedItemId = item.id;

  const drawer = document.getElementById("inspectorDrawer");
  if (drawer) drawer.classList.add("open");
  document.body.classList.add("drawer-open");

  const tablePropEl = document.getElementById("tableProportionLabel");
  if (tablePropEl) tablePropEl.textContent = "40% Diagnostic Table";

  renderMainView(false);
  setTimeout(() => {
    if (state.scanData) renderTreemap(getFilteredItems());
  }, 60);

  document.getElementById("drawerItemTitle").textContent = item.name;

  const catBadge = document.getElementById("drawerCategoryBadge");
  if (catBadge) {
    catBadge.textContent = item.subcategory || item.category;
  }

  const isLocked = state.skippedLockedPaths.has(item.path);
  const hasSaves = Boolean(item.has_saves);
  const safetyClass = isLocked || hasSaves ? "caution" : item.safety;
  const safetyLabel = isLocked
    ? "● Locked"
    : hasSaves
    ? "💾 Game Saves"
    : item.safety === "safe"
    ? "● Safe"
    : item.safety === "review"
    ? "● Review"
    : "● Caution";

  const saveGuardTitleEl = document.getElementById("drawerSaveGuardTitle");
  if (saveGuardTitleEl) {
    if (hasSaves) {
      saveGuardTitleEl.textContent = "💾 Contains Game Saves";
      saveGuardTitleEl.style.color = "#fbbf24";
    } else if (isLocked) {
      saveGuardTitleEl.textContent = "In Use by Process";
      saveGuardTitleEl.style.color = "#fca5a5";
    } else {
      saveGuardTitleEl.textContent = "Safe to Move";
      saveGuardTitleEl.style.color = "var(--safe-green)";
    }
  }

  const safetyBadge = document.getElementById("drawerSafetyBadge");
  safetyBadge.className = `safety-badge safety-${safetyClass}`;
  safetyBadge.textContent = safetyLabel;

  document.getElementById("drawerSizeBadge").textContent = item.size_fmt;
  document.getElementById("drawerAgeBadge").textContent =
    item.days_inactive === 0 ? "Active Today" : `${item.days_inactive}d inactive`;

  document.getElementById("drawerFullPath").textContent = item.path;
  document.getElementById("drawerRevealBtn").onclick = () => revealInExplorer(item.path);

  const saveNote = item.has_saves
    ? ` [💾 Save-Game Guardrail: Contains save files (${(item.save_samples || []).join(", ")})]`
    : "";
  document.getElementById("drawerReasonText").textContent = (item.reason || "") + saveNote;

  const relocateBtn = document.getElementById("drawerRelocateBtn");
  const checkLocksBtn = document.getElementById("drawerCheckLocksBtn");
  const recycleBtn = document.getElementById("drawerRecycleBtn");

  if (item.is_dir !== false) {
    relocateBtn.classList.remove("hidden");
    relocateBtn.onclick = () => openRelocateModal(item.id);
  } else {
    relocateBtn.classList.add("hidden");
  }

  if (checkLocksBtn) {
    checkLocksBtn.onclick = () => openLocksModal(item.path);
  }
  recycleBtn.onclick = () => recycleSingleChild(item.path, item.size_bytes, item.name);

  const hierarchyEl = document.getElementById("drawerHierarchyChain");
  const mediaBox = document.getElementById("drawerMediaBox");
  const treeListEl = document.getElementById("drawerTreeList");
  const lockAreaEl = document.getElementById("drawerLockStatusArea");

  hierarchyEl.innerHTML = `<span class="hierarchy-node">Loading path chain...</span>`;
  mediaBox.classList.add("hidden");
  treeListEl.innerHTML = `<div style="color:var(--text-secondary); font-size:0.76rem;">Scanning subfolder tree...</div>`;
  lockAreaEl.innerHTML = `<div style="color:var(--text-secondary); font-size:0.76rem;">Checking handles via <code>rstrtmgr.dll</code>...</div>`;

  await loadDrawerInspectionData(item.path);
}

async function loadDrawerInspectionData(targetPath) {
  const hierarchyEl = document.getElementById("drawerHierarchyChain");
  const mediaBox = document.getElementById("drawerMediaBox");
  const mediaContainer = document.getElementById("drawerMediaContainer");
  const childCountEl = document.getElementById("drawerChildCount");
  const treeListEl = document.getElementById("drawerTreeList");
  const lockAreaEl = document.getElementById("drawerLockStatusArea");

  try {
    const res = await fetch("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: targetPath }),
    });
    const json = await res.json();
    if (!json.ok) throw new Error(json.error || "Inspection failed");

    // 1. Dependency / Path Hierarchy Chain
    const chain = json.hierarchy || [];
    hierarchyEl.innerHTML = chain
      .map(
        (node, idx) =>
          `<span class="hierarchy-node" title="${escapeHtml(node.path)}">${escapeHtml(node.name)}</span>${
            idx < chain.length - 1 ? `<span class="hierarchy-sep">▸</span>` : ""
          }`
      )
      .join("");

    // 2. Scrubbable Media Preview (Image or Video)
    if (json.media_preview && json.media_preview.path) {
      const m = json.media_preview;
      const mediaUrl = `/api/media?path=${encodeURIComponent(m.path)}`;
      mediaBox.classList.remove("hidden");
      if (m.type === "video") {
        mediaContainer.innerHTML = `
          <div style="font-size:0.74rem; color:var(--text-secondary); margin-bottom:4px;">🎬 ${escapeHtml(m.name)} (Scrubbable Video Preview)</div>
          <video controls preload="metadata" src="${mediaUrl}"></video>
        `;
      } else {
        mediaContainer.innerHTML = `
          <div style="font-size:0.74rem; color:var(--text-secondary); margin-bottom:4px;">🖼️ ${escapeHtml(m.name)}</div>
          <img src="${mediaUrl}" alt="${escapeHtml(m.name)}" />
        `;
      }
    } else {
      mediaBox.classList.add("hidden");
      mediaContainer.innerHTML = "";
    }

    // 3. Interactive Folder Tree / Sub-Items (Matches Mockup `▸ hub (3.2 GB)`)
    const children = json.children || [];
    childCountEl.textContent = `${children.length} item${children.length === 1 ? "" : "s"}`;
    if (children.length === 0) {
      treeListEl.innerHTML = `<div style="color:var(--text-muted); font-size:0.76rem;">No subfolders or files inside.</div>`;
    } else {
      treeListEl.innerHTML = children
        .map(
          (ch) => `
          <div class="drawer-tree-item">
            <div class="drawer-tree-left">
              <span style="color:#94a3b8;">${ch.kind === "dir" ? "▸" : "•"}</span>
              <span class="drawer-tree-name" title="${escapeHtml(ch.path)}">${escapeHtml(ch.name)} <span style="color:#94a3b8;">(${escapeHtml(ch.size_fmt)})</span></span>
            </div>
            <div style="display:flex; align-items:center; gap:5px; flex-shrink:0;">
              ${
                ch.kind === "dir"
                  ? `<button class="btn btn-xs btn-ghost drawer-drill-btn" data-path="${escapeHtml(ch.path)}" title="Drill down into this subfolder">Open</button>`
                  : ""
              }
              <button class="btn btn-xs btn-caution-outline drawer-child-recycle-btn" data-path="${escapeHtml(
                ch.path
              )}" data-size="${ch.size_bytes}" data-name="${escapeHtml(ch.name)}" title="Recycle this item">🗑</button>
            </div>
          </div>
        `
        )
        .join("");
    }

    // 4. Lower Part: Locked Handles (rstrtmgr.dll)
    const locks = json.locks || [];
    if (locks.length === 0) {
      lockAreaEl.innerHTML = `
        <div class="lock-free-tag">
          <span>0 Processes locking this item — Ready for Action</span>
        </div>
      `;
    } else {
      const pids = locks.map((p) => p.pid);
      lockAreaEl.innerHTML = `
        <div style="display:flex; flex-direction:column; gap:8px;">
          <div class="lock-animated-tag">
            [🔒 ${locks.length} Process${locks.length === 1 ? "" : "es"} Locking This File]
          </div>
          <div style="font-size:0.76rem; color:var(--text-secondary);">
            ${locks.map((p) => `<strong>${escapeHtml(p.name)}</strong> (PID ${p.pid})`).join(", ")}
          </div>
          <button id="drawerForceUnblockBtn" class="btn btn-xs btn-caution-outline" style="align-self:flex-start;">
            Force Unblock (Terminate Locking App)
          </button>
        </div>
      `;
      const unblockBtn = document.getElementById("drawerForceUnblockBtn");
      if (unblockBtn) {
        unblockBtn.onclick = async () => {
          unblockBtn.disabled = true;
          unblockBtn.textContent = "Unblocking...";
          try {
            const kRes = await fetch("/api/kill-locks", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ pids }),
            });
            const kJson = await kRes.json();
            showToast(kJson.message || "Terminated locking process(es)");
            state.skippedLockedPaths.delete(targetPath);
            await loadDrawerInspectionData(targetPath);
            renderMainView(false);
          } catch (err) {
            showToast(`Unblock error: ${err.message}`);
          }
        };
      }
    }
  } catch (err) {
    treeListEl.innerHTML = `<div style="color:var(--caution-red); font-size:0.78rem;">${escapeHtml(err.message)}</div>`;
  }
}

function closeInspectorDrawer() {
  state.inspectedItemId = null;
  const drawer = document.getElementById("inspectorDrawer");
  if (drawer) drawer.classList.remove("open");
  document.body.classList.remove("drawer-open");
  const tablePropEl = document.getElementById("tableProportionLabel");
  if (tablePropEl) tablePropEl.textContent = "65% Diagnostic Table (Expanded)";
  renderMainView(false);
  setTimeout(() => {
    if (state.scanData) renderTreemap(getFilteredItems());
  }, 60);
}

// ============================================================================
// MAIN VIEW RENDERER (Visual Treemap + Clean Diagnostic Table)
// ============================================================================
function renderMainView(recomputeScroll = false) {
  if (!state.scanData) return;

  const splitWorkspace = document.getElementById("splitWorkspace");
  const insightsWrap = document.getElementById("insightsWrap");
  const junctionsWrap = document.getElementById("junctionsWrap");
  const filterControls = document.getElementById("filterControls");

  if (state.activeCategory === "system_insights") {
    if (splitWorkspace) splitWorkspace.classList.add("hidden");
    filterControls.classList.add("hidden");
    if (junctionsWrap) junctionsWrap.classList.add("hidden");
    insightsWrap.classList.remove("hidden");
    renderInsights();
    return;
  }

  if (state.activeCategory === "junctions") {
    if (splitWorkspace) splitWorkspace.classList.add("hidden");
    filterControls.classList.add("hidden");
    insightsWrap.classList.add("hidden");
    if (junctionsWrap) {
      junctionsWrap.classList.remove("hidden");
      renderJunctions();
    }
    return;
  }

  insightsWrap.classList.add("hidden");
  if (junctionsWrap) junctionsWrap.classList.add("hidden");
  filterControls.classList.remove("hidden");
  if (splitWorkspace) {
    splitWorkspace.classList.remove("hidden");
    splitWorkspace.classList.toggle("mode-expanded", state.treemapMode === "expanded");
    splitWorkspace.classList.toggle("mode-collapsed", state.treemapMode === "collapsed");
  }

  const filtered = getFilteredItems();

  // Render the Visual Treemap Canvas
  renderTreemap(filtered);

  const tbody = document.getElementById("itemsTableBody");
  tbody.innerHTML = "";

  if (filtered.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="6" style="text-align:center; padding: 42px; color: var(--text-secondary);">
          No matching items found in this category. Try another tab or lower the Min Size filter.
        </td>
      </tr>
    `;
    document.getElementById("toggleVisibleCheck").checked = false;
    return;
  }

  const activeTarget = getActiveTargetDrive();
  const targetLetter = activeTarget ? activeTarget.letter || "D:" : "D:";

  for (const item of filtered) {
    const isSelected = state.selectedIds.has(item.id);
    const isInspected = state.inspectedItemId === item.id;
    const tr = document.createElement("tr");
    tr.dataset.rowId = item.id;
    const classes = [];
    if (isSelected) classes.push("row-selected");
    if (isInspected) classes.push("row-inspected");
    tr.className = classes.join(" ");

    const hasSaves = Boolean(item.has_saves);
    const canRelocate = item.is_dir !== false;

    tr.innerHTML = `
      <td class="col-check">
        <input type="checkbox" class="row-check" data-id="${escapeHtml(item.id)}" ${isSelected ? "checked" : ""} />
      </td>
      <td>
        <div class="item-title">
          ${escapeHtml(item.name)}
          ${
            hasSaves
              ? `<span class="save-guardrail-badge" title="Save-Game Guardrail: Contains game save files (${escapeHtml(
                  (item.save_samples || []).join(", ")
                )})">💾 Contains Game Saves</span>`
              : ""
          }
        </div>
        <div class="item-subpath" title="${escapeHtml(item.path)}">${escapeHtml(item.path)}</div>
      </td>
      <td>
        <div class="cat-cell-wrap">
          <span class="cat-text">${escapeHtml(item.subcategory)}</span>
          ${
            canRelocate
              ? `<button type="button" class="btn-gold-relocate row-relocate-btn" data-id="${escapeHtml(
                  item.id
                )}" title="Offload this folder to ${escapeHtml(targetLetter)} via Directory Junction">Relocate to ${escapeHtml(
                  targetLetter
                )}</button>`
              : ""
          }
        </div>
      </td>
      <td style="white-space:nowrap; color:#cbd5e1;">
        ${item.days_inactive === 0 ? "Today" : `${item.days_inactive}d ago`}
      </td>
      <td style="font-weight:700; white-space:nowrap; color:#f9fafb;">
        ${escapeHtml(item.size_fmt)}
      </td>
      <td>
        <button type="button" class="inspect-btn" data-id="${escapeHtml(item.id)}" title="Open in 25% Inspector Drawer">
          Inspect
        </button>
      </td>
    `;

    tbody.appendChild(tr);
  }

  const allVisibleSelected = filtered.length > 0 && filtered.every((i) => state.selectedIds.has(i.id));
  document.getElementById("toggleVisibleCheck").checked = allVisibleSelected;

  if (recomputeScroll && state.inspectedItemId) {
    const activeRow = tbody.querySelector(`tr[data-row-id="${CSS.escape(state.inspectedItemId)}"]`);
    if (activeRow) {
      activeRow.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }
}

function renderInsights() {
  const wrap = document.getElementById("insightsWrap");
  const insights = state.scanData.system_insights || [];
  if (insights.length === 0) {
    wrap.innerHTML = `<div class="card">No special OS storage files detected.</div>`;
    return;
  }

  wrap.innerHTML = insights
    .map(
      (ins) => `
      <div class="insight-card">
        <span class="eyebrow">WINDOWS SYSTEM FILE (NON-DELETABLE DIRECTLY)</span>
        <h4>${escapeHtml(ins.name)}</h4>
        <div class="insight-size">${escapeHtml(ins.size_fmt)}</div>
        <div class="item-path" style="margin-bottom:8px;">${escapeHtml(ins.path)}</div>
        <p class="insight-advice">${escapeHtml(ins.advice)}</p>
        ${
          ins.command
            ? `<div style="margin-top:12px; display:flex; align-items:center; gap:8px;">
                 <code style="background:var(--bg-main); padding:5px 10px; border-radius:6px; font-size:0.8rem; border:1px solid var(--border-subtle);">${escapeHtml(
                   ins.command
                 )}</code>
                 <button class="btn btn-xs btn-ghost copy-cmd-btn" data-cmd="${escapeHtml(ins.command)}">Copy Command</button>
               </div>`
            : ""
        }
      </div>
    `
    )
    .join("");
}

function renderJunctions() {
  const wrap = document.getElementById("junctionsWrap");
  if (!wrap) return;
  const junctions = state.scanData.junctions || [];

  if (junctions.length === 0) {
    wrap.innerHTML = `
      <div class="card" style="grid-column: 1 / -1; text-align:center; padding: 40px 24px;">
        <h3 style="margin-bottom: 8px;">No Active Relocated Links Yet</h3>
        <p style="color: var(--text-secondary); font-size: 0.9rem;">
          When you use <strong>Offload to D: via Junction</strong> on any game, mod archive, or app folder, it is logged in <code>junction_ledger.json</code> and appears here so you can monitor or restore it back to C: anytime in one click.
        </p>
      </div>
    `;
    return;
  }

  wrap.innerHTML = junctions
    .map(
      (j) => {
        const badgeClass =
          j.status === "active"
            ? "safety-safe"
            : j.status === "offline"
            ? "safety-caution"
            : "safety-review";
        return `
      <div class="insight-card">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; gap:8px; flex-wrap:wrap;">
          <span class="eyebrow">DIRECTORY JUNCTION (C: → ${escapeHtml(j.target_drive || "D:")})</span>
          <span class="safety-badge ${badgeClass}">${escapeHtml(
          j.status_label || "Active Junction Link"
        )}</span>
        </div>
        <h4>${escapeHtml(j.name)}</h4>
        <div class="insight-size" style="color: var(--safe-green);">${escapeHtml(j.size_fmt)} Saved on C:</div>
        <div class="junction-arrow-box">
          <div><strong style="color:#60a5fa;">C: Link:</strong> ${escapeHtml(j.source_path)}</div>
          <div style="margin-top:4px;"><strong style="color:var(--safe-green);">Target Data:</strong> ${escapeHtml(
            j.target_path
          )}</div>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center; margin-top:12px;">
          <span style="font-size:0.76rem; color:var(--text-muted);">Relocated: ${escapeHtml(j.created_at || "")}</span>
          <div style="display:flex; gap:8px;">
            ${
              j.status === "offline"
                ? `<span class="offline-watchdog-badge">⚠️ Target Drive Offline</span>`
                : `<button class="btn btn-xs btn-ghost reveal-junc-btn" data-path="${escapeHtml(j.target_path)}">Open on Target</button>`
            }
            ${
              j.can_restore
                ? `<button class="btn btn-xs btn-caution-outline restore-junc-btn" data-src="${escapeHtml(
                    j.source_path
                  )}" data-name="${escapeHtml(j.name)}">Restore Back to C:</button>`
                : ""
            }
          </div>
        </div>
      </div>
    `;
      }
    )
    .join("");
}

async function openLocksModal(targetPath) {
  const modal = document.getElementById("locksModal");
  const pathEl = document.getElementById("locksTargetPath");
  const listEl = document.getElementById("locksListContainer");
  const killBtn = document.getElementById("killAllLocksBtn");

  pathEl.textContent = targetPath;
  listEl.innerHTML = `<div style="padding:18px; text-align:center; color:var(--text-secondary);">Querying Windows Restart Manager (<code>rstrtmgr.dll</code>) for active file locks...</div>`;
  killBtn.classList.add("hidden");
  modal.classList.remove("hidden");

  try {
    const res = await fetch("/api/locks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: targetPath }),
    });
    const json = await res.json();
    const procs = json.processes || [];

    if (procs.length === 0) {
      listEl.innerHTML = `
        <div style="padding:20px; text-align:center; color:var(--safe-green);">
          <strong>No active user-space process locks detected!</strong>
          <div style="font-size:0.82rem; color:var(--text-secondary); margin-top:4px;">
            This folder or file is free to be recycled or relocated to D:.
          </div>
        </div>
      `;
      return;
    }

    listEl.innerHTML = procs
      .map(
        (p) => `
        <div class="modal-list-item">
          <div>
            <div style="font-weight:700; color:var(--text-primary);">${escapeHtml(p.name)}</div>
            <div class="item-path">PID: ${p.pid}${p.service ? ` • Service: ${escapeHtml(p.service)}` : ""}</div>
          </div>
          <span class="safety-badge safety-caution">Holding Lock</span>
        </div>
      `
      )
      .join("");

    const pids = procs.map((p) => p.pid);
    killBtn.classList.remove("hidden");
    killBtn.onclick = async () => {
      killBtn.disabled = true;
      killBtn.textContent = "Closing Process(es)...";
      try {
        const kRes = await fetch("/api/kill-locks", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ pids }),
        });
        const kJson = await kRes.json();
        showToast(kJson.message || "Closed locking process(es)");
        state.skippedLockedPaths.delete(targetPath);
        modal.classList.add("hidden");
        if (state.inspectedItemId) {
          await loadDrawerInspectionData(targetPath);
        }
        renderMainView();
      } catch (err) {
        showToast(`Error: ${err.message}`);
      } finally {
        killBtn.disabled = false;
        killBtn.textContent = "Close Locking App(s) & Unlock";
      }
    };
  } catch (err) {
    listEl.innerHTML = `<div style="padding:18px; color:var(--caution-red);">Error checking locks: ${escapeHtml(
      err.message
    )}</div>`;
  }
}

async function executeRestoreJunction(sourcePath, folderName) {
  if (
    !confirm(
      `Restore '${folderName}' back to your C: drive?\n\nThis will remove the C: Directory Junction and move all files from D: back to ${sourcePath}.`
    )
  ) {
    return;
  }

  showToast(`Restoring ${folderName} back to C: drive...`);
  try {
    const res = await fetch("/api/junctions/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_path: sourcePath }),
    });
    const json = await res.json();
    if (!json.ok) throw new Error(json.message || "Restore failed");
    showToast(json.message || `Restored ${folderName} to C:!`);
    await runScan();
  } catch (err) {
    showToast(`Restore Error: ${err.message}`);
  }
}

function updateSelectionDock() {
  if (!state.scanData) return;
  const selectedItems = state.scanData.items.filter((i) => state.selectedIds.has(i.id));
  const totalBytes = selectedItems.reduce((acc, i) => acc + i.size_bytes, 0);

  document.getElementById("selectedCountText").textContent =
    `${selectedItems.length} item${selectedItems.length === 1 ? "" : "s"}`;
  document.getElementById("selectedSizeText").textContent = formatBytes(totalBytes);
  document.getElementById("driveMarkedText").textContent = formatBytes(totalBytes);

  const reviewBtn = document.getElementById("reviewQueueBtn");
  reviewBtn.disabled = selectedItems.length === 0;
  const cleanBtnTextEl = document.getElementById("cleanBtnText");
  if (cleanBtnTextEl) {
    cleanBtnTextEl.textContent = `Clean & Recycle Selection (${formatBytes(totalBytes)})`;
  }

  // Dual-Action Bottom Bar: enable "Offload Selection to D: via Junction" when 1+ directories are selected
  const selectedDirs = selectedItems.filter((i) => i.is_dir !== false);
  const offloadBytes = selectedDirs.reduce((acc, i) => acc + i.size_bytes, 0);
  const offloadBtn = document.getElementById("offloadSelectionBtn");
  if (offloadBtn) {
    offloadBtn.disabled = selectedDirs.length === 0;
  }

  // Update Projections Column Delta Readouts (C: +Selected / D: -Relocated)
  const projCDeltaEl = document.getElementById("projCDeltaText");
  if (projCDeltaEl) {
    projCDeltaEl.textContent = `+${formatBytes(totalBytes)}`;
  }
  const projDDeltaEl = document.getElementById("projDDeltaText");
  if (projDDeltaEl) {
    const inspectedDirBytes =
      offloadBytes > 0
        ? offloadBytes
        : state.inspectedItemId
        ? state.scanData.items.find((x) => x.id === state.inspectedItemId)?.size_bytes || 0
        : 0;
    projDDeltaEl.textContent = `-${formatBytes(inspectedDirBytes)}`;
  }

  // 1. Dynamic Source C: Projected Free-Space Calculation & Circular Capacity Gauge
  const drive = state.scanData.drive;
  if (drive && drive.total_bytes > 0) {
    const reclaimPct = Math.min(drive.used_percent, (totalBytes / drive.total_bytes) * 100);
    const remainingUsedPct = Math.max(0, drive.used_percent - reclaimPct);
    document.getElementById("driveUsedBar").style.width = `${remainingUsedPct.toFixed(1)}%`;
    document.getElementById("driveReclaimBar").style.width = `${reclaimPct.toFixed(1)}%`;

    const projCFreeEl = document.getElementById("driveProjectedFreeText");
    if (projCFreeEl) {
      const projectedCFree = Math.min(drive.total_bytes, (drive.free_bytes || 0) + totalBytes);
      projCFreeEl.textContent = formatBytes(projectedCFree);
    }

    // Update Source (C:) SVG Circular Capacity Gauge (r = 33, circumference = 207.35)
    const ringFillEl = document.getElementById("sourceDriveRingFill");
    const ringPctEl = document.getElementById("sourceDriveRingPct");
    const circumference = 207.35;
    const displayPct = Math.round(remainingUsedPct);
    if (ringPctEl) {
      ringPctEl.textContent = `${displayPct}%`;
    }
    if (ringFillEl) {
      const offset = circumference - (Math.min(100, Math.max(0, remainingUsedPct)) / 100) * circumference;
      ringFillEl.style.strokeDashoffset = `${offset.toFixed(2)}`;
      ringFillEl.style.stroke =
        displayPct >= 90 ? "#ef4444" : displayPct >= 78 ? "#f59e0b" : "#38bdf8";
    }
  }

  // 2. Dynamic Target Drive Projected Free-Space Calculation
  const activeTarget = getActiveTargetDrive();
  const projTargetTextEl = document.getElementById("targetDriveProjectedText");
  const projTargetBarEl = document.getElementById("targetDriveProjectedBar");
  if (activeTarget && activeTarget.total_bytes > 0) {
    const projectedTargetFree = Math.max(0, (activeTarget.free_bytes || 0) - offloadBytes);
    if (projTargetTextEl) {
      projTargetTextEl.textContent = formatBytes(projectedTargetFree);
    }
    if (projTargetBarEl) {
      const maxRemainingPct = Math.max(0, 100 - (activeTarget.used_percent || 0));
      const intakePct = Math.min(maxRemainingPct, (offloadBytes / activeTarget.total_bytes) * 100);
      projTargetBarEl.style.width = `${intakePct.toFixed(1)}%`;
    }
  } else {
    if (projTargetTextEl) projTargetTextEl.textContent = "--";
    if (projTargetBarEl) projTargetBarEl.style.width = "0%";
  }
}

async function recycleSingleChild(path, sizeBytes, name) {
  try {
    showToast(`Moving ${name} to Recycle Bin...`);
    const res = await fetch("/api/recycle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths: [path], sizes: { [path]: Number(sizeBytes) || 0 } }),
    });
    const json = await res.json();
    if (!json.ok || json.succeeded.length === 0) {
      throw new Error((json.failed && json.failed[0]?.error) || "File is locked or in use");
    }
    showToast(`Recycled ${name} (${json.reclaimed_fmt})!`);
    await runScan();
  } catch (err) {
    showToast(`Could not recycle: ${err.message}`);
  }
}

function renderRelocatePreflightMapping() {
  const batchWrap = document.getElementById("relocateBatchListWrap");
  const batchList = document.getElementById("relocateBatchList");
  const customDest = (document.getElementById("relocateCustomPathInput")?.value || state.defaultOffloadRoot).replace(
    /\\+$/,
    ""
  );
  if (!batchWrap || !batchList) return;
  batchWrap.classList.remove("hidden");

  const itemsToMap =
    state.relocateBatchItems && state.relocateBatchItems.length > 0
      ? state.relocateBatchItems
      : state.relocateTargetItem
      ? [state.relocateTargetItem]
      : [];

  batchList.innerHTML = itemsToMap
    .map((item) => {
      const leaf = item.path.split("\\").pop() || item.name;
      const destFull =
        itemsToMap.length === 1 && customDest.toLowerCase().endsWith(leaf.toLowerCase())
          ? customDest
          : `${customDest}\\${leaf}`;
      return `
        <div class="modal-list-item" style="align-items:flex-start;">
          <div style="flex:1; min-width:0;">
            <div style="font-weight:700; color:var(--text-primary);">${escapeHtml(item.name)}</div>
            <div class="item-path" style="margin-top:2px;"><strong style="color:#60a5fa;">Source (C:):</strong> ${escapeHtml(item.path)}</div>
            <div class="item-path" style="color:#34d399;"><strong style="color:var(--safe-green);">Target (NTFS):</strong> ${escapeHtml(destFull)}</div>
          </div>
          <div style="font-weight:700; color:var(--safe-green); white-space:nowrap;">${escapeHtml(item.size_fmt)}</div>
        </div>
      `;
    })
    .join("");
}

async function openRelocateModal(itemId) {
  if (!state.scanData) return;
  const item = state.scanData.items.find((i) => i.id === itemId);
  if (!item) return;

  state.relocateTargetItem = item;
  state.relocateBatchItems = [];

  document.getElementById("relocatePresetWrap").classList.remove("hidden");
  document.getElementById("relocateCustomPathLabel").textContent =
    "Target NTFS Destination Path (Edit freely or click Browse):";

  document.getElementById("relocateFolderName").textContent = item.name;
  document.getElementById("relocateFolderSize").textContent = item.size_fmt;
  document.getElementById("relocateSourcePath").textContent = item.path;

  const presetSelect = document.getElementById("relocatePresetSelect");
  const customInput = document.getElementById("relocateCustomPathInput");
  presetSelect.innerHTML = `<option value="">Loading smart destination options...</option>`;
  customInput.value = "";

  document.getElementById("relocateModal").classList.remove("hidden");

  try {
    const res = await fetch("/api/relocate-presets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: item.path }),
    });
    const json = await res.json();
    const suggestions = json.suggestions || [];

    const customRoot = (document.getElementById("defaultPipelinePathInput")?.value || state.defaultOffloadRoot).replace(
      /\\+$/,
      ""
    );
    const leaf = item.path.split("\\").pop() || item.name;
    const customMountFull = `${customRoot}\\${leaf}`;

    const merged = [
      { label: `Pipeline Mount (${customMountFull})`, target_full: customMountFull },
      ...suggestions.filter((s) => s.target_full.toLowerCase() !== customMountFull.toLowerCase()),
    ];

    presetSelect.innerHTML = merged
      .map(
        (s, idx) =>
          `<option value="${escapeHtml(s.target_full)}" ${idx === 0 ? "selected" : ""}>${escapeHtml(
            s.label
          )}</option>`
      )
      .join("");
    customInput.value = merged[0].target_full;
    renderRelocatePreflightMapping();
  } catch (err) {
    const fallback = `${state.defaultOffloadRoot}\\${item.name}`;
    customInput.value = fallback;
    renderRelocatePreflightMapping();
  }
}

function openOffloadSelectionModal() {
  if (!state.scanData) return;
  const selectedDirs = state.scanData.items.filter(
    (i) => state.selectedIds.has(i.id) && i.is_dir !== false
  );
  if (selectedDirs.length === 0) {
    showToast("Please select at least one folder to offload via Directory Junction.");
    return;
  }

  // If exactly 1 folder is selected, use the single-folder Relocate modal with smart presets
  if (selectedDirs.length === 1) {
    openRelocateModal(selectedDirs[0].id);
    return;
  }

  // Multiple folders selected: open Batch Offload mode
  state.relocateTargetItem = null;
  state.relocateBatchItems = selectedDirs;

  const totalBytes = selectedDirs.reduce((acc, i) => acc + i.size_bytes, 0);
  document.getElementById("relocateFolderName").textContent = `${selectedDirs.length} Selected Folders`;
  document.getElementById("relocateFolderSize").textContent = formatBytes(totalBytes);
  document.getElementById("relocateSourcePath").textContent = "C:\\ (Multiple Selected Folders)";

  document.getElementById("relocatePresetWrap").classList.add("hidden");
  document.getElementById("relocateCustomPathLabel").textContent =
    "Destination Root Folder on Target NTFS Volume (Each folder will be linked inside here):";

  const customRoot = (document.getElementById("defaultPipelinePathInput")?.value || state.defaultOffloadRoot).replace(
    /\\+$/,
    ""
  );
  document.getElementById("relocateCustomPathInput").value = customRoot;
  renderRelocatePreflightMapping();
  document.getElementById("relocateModal").classList.remove("hidden");
}

async function browseRelocateFolder() {
  const item = state.relocateTargetItem;
  const customInput = document.getElementById("relocateCustomPathInput");
  const browseBtn = document.getElementById("browseRelocateFolderBtn");
  browseBtn.disabled = true;
  browseBtn.textContent = "Opening Picker...";

  try {
    const res = await fetch("/api/pick-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial_dir: "D:\\" }),
    });
    const json = await res.json();
    if (json.ok && json.path) {
      const chosen = json.path.replace(/\\+$/, "");
      if (item) {
        const folderLeaf = item.path.split("\\").pop() || "";
        if (folderLeaf && !chosen.toLowerCase().endsWith(folderLeaf.toLowerCase())) {
          customInput.value = `${chosen}\\${folderLeaf}`;
        } else {
          customInput.value = chosen;
        }
      } else {
        customInput.value = chosen;
      }
    }
  } catch (err) {
    showToast(`Folder picker error: ${err.message}`);
  } finally {
    browseBtn.disabled = false;
    browseBtn.textContent = "Browse Folder...";
  }
}

async function executeRelocateFolder() {
  const customTargetDir = document.getElementById("relocateCustomPathInput").value.trim();
  if (!customTargetDir) {
    showToast("Please select or enter a destination folder path.");
    return;
  }

  const btn = document.getElementById("confirmRelocateBtn");
  btn.disabled = true;
  btn.textContent = "Moving & Linking (Please wait)...";

  try {
    if (state.relocateBatchItems && state.relocateBatchItems.length > 0) {
      const paths = state.relocateBatchItems.map((i) => i.path);
      const res = await fetch("/api/relocate-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths, dest_root: customTargetDir }),
      });
      const json = await res.json();
      if (!json.ok) {
        const firstErr = (json.failed && json.failed[0]?.error) || json.message || "Batch offload failed";
        throw new Error(firstErr);
      }
      document.getElementById("relocateModal").classList.add("hidden");
      showToast(`Success! ${json.message} (${json.reclaimed_fmt} freed on C:)`);
      await runScan();
      return;
    }

    const item = state.relocateTargetItem;
    if (!item) return;

    const res = await fetch("/api/relocate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: item.path, target_dir: customTargetDir }),
    });
    const json = await res.json();
    if (!json.ok) throw new Error(json.message || "Relocation failed");

    document.getElementById("relocateModal").classList.add("hidden");
    showToast(`Success! ${json.message} (${json.reclaimed_fmt} freed on C:)`);
    await runScan();
  } catch (err) {
    showToast(`Relocate Error: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Confirm Offload";
  }
}

async function revealInExplorer(path) {
  try {
    const res = await fetch("/api/reveal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    const json = await res.json();
    if (!json.ok) throw new Error(json.message || "Could not open Explorer");
    showToast("Opened in Windows File Explorer");
  } catch (err) {
    showToast(`Explorer error: ${err.message}`);
  }
}

function openConfirmModal() {
  if (!state.scanData) return;
  const selectedItems = state.scanData.items.filter((i) => state.selectedIds.has(i.id));
  if (selectedItems.length === 0) return;

  const totalBytes = selectedItems.reduce((acc, i) => acc + i.size_bytes, 0);
  document.getElementById("modalItemCount").textContent = selectedItems.length;
  document.getElementById("modalTotalSize").textContent = formatBytes(totalBytes);

  const hasNonSafe = selectedItems.some((i) => i.safety !== "safe");
  const warningEl = document.getElementById("modalReviewWarning");
  if (hasNonSafe) {
    warningEl.classList.remove("hidden");
  } else {
    warningEl.classList.add("hidden");
  }

  const listEl = document.getElementById("modalItemsList");
  listEl.innerHTML = selectedItems
    .map(
      (item) => `
      <div class="modal-list-item">
        <div>
          <div style="font-weight:600;">${escapeHtml(item.name)}</div>
          <div class="item-path">${escapeHtml(item.path)}</div>
        </div>
        <div style="text-align:right; white-space:nowrap;">
          <div style="font-weight:700;">${escapeHtml(item.size_fmt)}</div>
          <span class="safety-badge safety-${escapeHtml(item.safety)}" style="font-size:0.68rem; padding: 2px 7px;">
            ${escapeHtml(item.safety.toUpperCase())}
          </span>
        </div>
      </div>
    `
    )
    .join("");

  document.getElementById("confirmModal").classList.remove("hidden");
}

async function executeRecycleCleanup() {
  if (!state.scanData) return;
  const selectedItems = state.scanData.items.filter((i) => state.selectedIds.has(i.id));
  if (selectedItems.length === 0) return;

  const confirmBtn = document.getElementById("confirmRecycleBtn");
  confirmBtn.disabled = true;
  confirmBtn.textContent = "Moving to Recycle Bin...";

  const paths = selectedItems.map((i) => i.path);
  const sizes = {};
  for (const item of selectedItems) {
    sizes[item.path] = item.size_bytes;
  }

  try {
    const res = await fetch("/api/recycle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths, sizes }),
    });
    const json = await res.json();
    if (!json.ok) throw new Error(json.error || "Cleanup failed");

    for (const f of json.failed || []) {
      state.skippedLockedPaths.add(f.path);
    }
    for (const s of json.succeeded || []) {
      if (s.message && s.message.includes("skipped")) {
        state.skippedLockedPaths.add(s.path);
      }
    }

    state.selectedIds.clear();
    document.getElementById("confirmModal").classList.add("hidden");

    if (json.succeeded.length > 0) {
      showToast(
        `Cleaned ${json.succeeded.length} item(s) — Reclaimed ${json.reclaimed_fmt}!` +
          (json.failed.length > 0 ? ` (${json.failed.length} active/in-use skipped)` : "")
      );
    } else {
      showToast(
        `Skipped ${json.failed.length} item(s): Remaining files inside are actively locked by Windows or a running program.`
      );
    }

    await runScan();
  } catch (err) {
    showToast(`Cleanup error: ${err.message}`);
  } finally {
    confirmBtn.disabled = false;
    confirmBtn.textContent = "Confirm Clean";
  }
}

async function checkForUpdates(silent = false) {
  const btn = document.getElementById("checkUpdateBtn");
  const textEl = document.getElementById("checkUpdateText") || btn;
  if (!btn) return;
  if (!silent) {
    btn.disabled = true;
    textEl.textContent = "Checking GitHub...";
  }

  try {
    const res = await fetch("/api/check-update");
    const json = await res.json();
    if (!json.ok) {
      if (!silent) showToast(json.error || "No published release found on GitHub yet.");
      textEl.textContent = "v1.0.0 Production — Check Updates";
      btn.disabled = false;
      return;
    }

    if (json.has_update) {
      btn.disabled = false;
      textEl.textContent = `v${json.latest_version} Update Available — 1-Click Install`;
      btn.onclick = async () => {
        btn.disabled = true;
        textEl.textContent = "Downloading Update...";
        showToast(`Downloading RootSweep v${json.latest_version} from GitHub...`);
        const upRes = await fetch("/api/install-update", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ download_url: json.download_url || "" }),
        });
        const upJson = await upRes.json();
        showToast(upJson.message || upJson.error || "Launching installer...");
      };
      if (!silent) {
        showToast(`New version v${json.latest_version} is available! Click the pill button to install.`);
      }
    } else {
      textEl.textContent = `v${json.current_version || "1.0.0"} Up to Date`;
      btn.disabled = false;
      if (!silent) {
        showToast(`You are on the latest version (v${json.current_version}).`);
      }
    }
  } catch (err) {
    if (!silent) showToast(`Update check error: ${err.message}`);
    textEl.textContent = "v0.5.0 Production — Check Updates";
    btn.disabled = false;
  }
}

// Event Listeners
document.addEventListener("DOMContentLoaded", () => {
  const checkUpdateBtn = document.getElementById("checkUpdateBtn");
  if (checkUpdateBtn) {
    checkUpdateBtn.addEventListener("click", () => checkForUpdates(false));
  }
  setTimeout(() => checkForUpdates(true), 2000);
  document.getElementById("rescanBtn").addEventListener("click", runScan);

  // 1. Dual-Drive Pipeline: Target Drive Dropdown, Subtle Advanced Mounts Toggle & Folder Picker
  const targetDriveSelect = document.getElementById("targetDriveSelect");
  if (targetDriveSelect) {
    targetDriveSelect.addEventListener("change", (e) => {
      state.selectedTargetDrive = e.target.value;
      const defaultPathInput = document.getElementById("defaultPipelinePathInput");
      if (defaultPathInput) {
        delete defaultPathInput.dataset.userEdited;
      }
      renderTargetDriveCard();
      updateSelectionDock();
    });
  }

  const toggleMountsBtn = document.getElementById("toggleAdvancedMountsBtn");
  const mountsDrawer = document.getElementById("advancedMountsDrawer");
  if (toggleMountsBtn && mountsDrawer) {
    toggleMountsBtn.addEventListener("click", () => {
      mountsDrawer.classList.toggle("hidden");
    });
  }

  const defaultPathInput = document.getElementById("defaultPipelinePathInput");
  if (defaultPathInput) {
    defaultPathInput.addEventListener("input", () => {
      defaultPathInput.dataset.userEdited = "true";
      state.defaultOffloadRoot = defaultPathInput.value.trim();
    });
  }

  const pickDefaultMountBtn = document.getElementById("pickDefaultMountBtn");
  if (pickDefaultMountBtn) {
    pickDefaultMountBtn.addEventListener("click", async () => {
      pickDefaultMountBtn.disabled = true;
      pickDefaultMountBtn.textContent = "...";
      try {
        const res = await fetch("/api/pick-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ initial_dir: state.defaultOffloadRoot || "D:\\" }),
        });
        const json = await res.json();
        if (json.ok && json.path) {
          state.defaultOffloadRoot = json.path;
          if (defaultPathInput) {
            defaultPathInput.value = json.path;
            defaultPathInput.dataset.userEdited = "true";
          }
          showToast(`Default offload pipeline path set to ${json.path}`);
        }
      } catch (err) {
        showToast(`Picker error: ${err.message}`);
      } finally {
        pickDefaultMountBtn.disabled = false;
        pickDefaultMountBtn.textContent = "Browse...";
      }
    });
  }

  // 2. Treemap View Mode Toggle (Split / Expand Full Width / Collapse)
  const modeGroup = document.getElementById("treemapModeGroup");
  if (modeGroup) {
    modeGroup.addEventListener("click", (e) => {
      const btn = e.target.closest(".tmode-link, .tmode-btn");
      if (!btn) return;
      modeGroup.querySelectorAll(".tmode-link, .tmode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.treemapMode = btn.dataset.mode || "split";
      renderMainView(false);
    });
  }

  // Interactive Visual Treemap Canvas Events (Rich Hover Tooltip + Click Sync)
  const canvas = document.getElementById("treemapCanvas");
  const hoverBar = document.getElementById("treemapHoverBar");
  const tooltip = document.getElementById("treemapTooltip");
  if (canvas) {
    canvas.addEventListener("mousemove", (e) => {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      let hit = null;
      for (const r of state.treemapRects) {
        if (mx >= r.x && mx <= r.x + r.w && my >= r.y && my <= r.y + r.h) {
          hit = r.item;
          break;
        }
      }

      const newHoverId = hit ? hit.id : null;
      if (newHoverId !== state.hoveredTreemapId) {
        state.hoveredTreemapId = newHoverId;
        renderTreemap(getFilteredItems());
      }

      if (tooltip) {
        if (hit) {
          tooltip.classList.remove("hidden");
          tooltip.innerHTML = `
            <div class="treemap-tooltip-title">${escapeHtml(hit.name)}</div>
            <div class="treemap-tooltip-meta">
              <strong style="color:#34d399;">${escapeHtml(hit.size_fmt)}</strong>
              <span>•</span>
              <span style="color:#c084fc;">${escapeHtml(hit.subcategory || hit.category)}</span>
            </div>
            <div class="treemap-tooltip-path">${escapeHtml(hit.path)}</div>
          `;
          const maxLeft = Math.max(8, rect.width - 320);
          const maxTop = Math.max(8, rect.height - 96);
          const tx = Math.min(maxLeft, Math.max(8, mx + 14));
          const ty = Math.min(maxTop, Math.max(8, my + 14));
          tooltip.style.left = `${tx}px`;
          tooltip.style.top = `${ty}px`;
        } else {
          tooltip.classList.add("hidden");
        }
      }

      if (hoverBar) {
        if (hit) {
          hoverBar.innerHTML = `<strong style="color:#f9fafb;">${escapeHtml(hit.size_fmt)}</strong> • <span style="color:#60a5fa;">${escapeHtml(hit.name)}</span> (${escapeHtml(hit.subcategory)}) — ${escapeHtml(hit.path)}`;
        } else {
          hoverBar.textContent =
            "Hover over any block to preview path & size — Click to select & open Inspector Drawer";
        }
      }
    });

    canvas.addEventListener("mouseleave", () => {
      if (tooltip) tooltip.classList.add("hidden");
      if (state.hoveredTreemapId !== null) {
        state.hoveredTreemapId = null;
        renderTreemap(getFilteredItems());
      }
    });

    canvas.addEventListener("click", (e) => {
      const rect = canvas.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;

      let hit = null;
      for (const r of state.treemapRects) {
        if (mx >= r.x && mx <= r.x + r.w && my >= r.y && my <= r.y + r.h) {
          hit = r.item;
          break;
        }
      }

      if (hit) {
        if (state.selectedIds.has(hit.id)) {
          state.selectedIds.delete(hit.id);
        } else {
          state.selectedIds.add(hit.id);
        }
        updateSelectionDock();
        openInspectorDrawer(hit);
        renderMainView(true);
      }
    });

    window.addEventListener("resize", () => {
      if (state.scanData) renderTreemap(getFilteredItems());
    });
  }

  // 3. Slide-Over Inspector Drawer Events ([✕] button + Escape key to deselect row & collapse drawer)
  const closeDrawerBtn = document.getElementById("closeDrawerBtn");
  if (closeDrawerBtn) {
    closeDrawerBtn.addEventListener("click", closeInspectorDrawer);
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const confirmModal = document.getElementById("confirmModal");
      const relocateModal = document.getElementById("relocateModal");
      const locksModal = document.getElementById("locksModal");
      if (confirmModal && !confirmModal.classList.contains("hidden")) {
        confirmModal.classList.add("hidden");
        return;
      }
      if (relocateModal && !relocateModal.classList.contains("hidden")) {
        relocateModal.classList.add("hidden");
        return;
      }
      if (locksModal && !locksModal.classList.contains("hidden")) {
        locksModal.classList.add("hidden");
        return;
      }
      if (state.inspectedItemId !== null) {
        closeInspectorDrawer();
      }
    }
  });

  const drawerTreeList = document.getElementById("drawerTreeList");
  if (drawerTreeList) {
    drawerTreeList.addEventListener("click", (e) => {
      const drillBtn = e.target.closest(".drawer-drill-btn");
      if (drillBtn) {
        const subPath = drillBtn.dataset.path;
        document.getElementById("drawerFullPath").textContent = subPath;
        loadDrawerInspectionData(subPath);
        return;
      }
      const recycleChildBtn = e.target.closest(".drawer-child-recycle-btn");
      if (recycleChildBtn) {
        recycleSingleChild(
          recycleChildBtn.dataset.path,
          recycleChildBtn.dataset.size,
          recycleChildBtn.dataset.name
        );
      }
    });
  }

  document.getElementById("categoryTabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeCategory = btn.dataset.cat;
    renderMainView();
  });

  document.getElementById("searchInput").addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    renderMainView();
  });

  document.getElementById("safetyFilter").addEventListener("change", (e) => {
    state.safetyFilter = e.target.value;
    renderMainView();
  });

  document.getElementById("sortSelect").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    renderMainView();
  });

  document.getElementById("itemsTableBody").addEventListener("change", (e) => {
    if (e.target.classList.contains("row-check")) {
      const id = e.target.dataset.id;
      if (e.target.checked) {
        state.selectedIds.add(id);
      } else {
        state.selectedIds.delete(id);
      }
      renderMainView();
      updateSelectionDock();
    }
  });

  document.getElementById("itemsTableBody").addEventListener("click", (e) => {
    if (e.target.classList.contains("row-check")) return;

    const relocateRowBtn = e.target.closest(".row-relocate-btn");
    if (relocateRowBtn) {
      openRelocateModal(relocateRowBtn.dataset.id);
      return;
    }

    const inspectBtn = e.target.closest(".inspect-btn");
    if (inspectBtn) {
      const item = (state.scanData?.items || []).find((i) => i.id === inspectBtn.dataset.id);
      if (item) openInspectorDrawer(item);
      return;
    }

    // Clicking any row in the table opens the 25% Slide-Over Inspector Drawer!
    const tr = e.target.closest("tr[data-row-id]");
    if (tr && state.scanData) {
      const item = state.scanData.items.find((i) => i.id === tr.dataset.rowId);
      if (item) openInspectorDrawer(item);
    }
  });

  const junctionsWrapEl = document.getElementById("junctionsWrap");
  if (junctionsWrapEl) {
    junctionsWrapEl.addEventListener("click", (e) => {
      const revealJuncBtn = e.target.closest(".reveal-junc-btn");
      if (revealJuncBtn) {
        revealInExplorer(revealJuncBtn.dataset.path);
        return;
      }
      const restoreJuncBtn = e.target.closest(".restore-junc-btn");
      if (restoreJuncBtn) {
        executeRestoreJunction(restoreJuncBtn.dataset.src, restoreJuncBtn.dataset.name);
      }
    });
  }

  document.getElementById("closeLocksModalBtn").addEventListener("click", () => {
    document.getElementById("locksModal").classList.add("hidden");
  });
  document.getElementById("cancelLocksModalBtn").addEventListener("click", () => {
    document.getElementById("locksModal").classList.add("hidden");
  });

  document.getElementById("insightsWrap").addEventListener("click", (e) => {
    const copyBtn = e.target.closest(".copy-cmd-btn");
    if (copyBtn) {
      navigator.clipboard.writeText(copyBtn.dataset.cmd);
      showToast(`Copied command: ${copyBtn.dataset.cmd}`);
    }
  });

  document.getElementById("toggleVisibleCheck").addEventListener("change", (e) => {
    const visible = getFilteredItems();
    if (e.target.checked) {
      visible.forEach((i) => state.selectedIds.add(i.id));
    } else {
      visible.forEach((i) => state.selectedIds.delete(i.id));
    }
    renderMainView();
    updateSelectionDock();
  });

  document.getElementById("selectAllSafeBtn").addEventListener("click", () => {
    if (!state.scanData) return;
    let count = 0;
    for (const item of state.scanData.items) {
      if (item.safety === "safe" && !item.has_saves && !state.skippedLockedPaths.has(item.path)) {
        state.selectedIds.add(item.id);
        count++;
      }
    }
    renderMainView();
    updateSelectionDock();
    showToast(`Marked ${count} 'Safe to Clean' items`);
  });

  document.getElementById("clearSelectionBtn").addEventListener("click", () => {
    state.selectedIds.clear();
    renderMainView();
    updateSelectionDock();
  });

  document.getElementById("openRecycleBinBtn").addEventListener("click", async () => {
    await fetch("/api/recycle-bin/open", { method: "POST", body: "{}" });
    showToast("Opened Windows Recycle Bin");
  });

  document.getElementById("emptyRecycleBinBtn").addEventListener("click", async () => {
    if (!confirm("Permanently empty all items currently in your Windows Recycle Bin?")) return;
    const res = await fetch("/api/recycle-bin/empty", { method: "POST", body: "{}" });
    const json = await res.json();
    showToast(json.message || "Recycle Bin updated");
    await runScan();
  });

  // 4. Dual-Action Bottom Bar Buttons
  document.getElementById("reviewQueueBtn").addEventListener("click", openConfirmModal);
  const offloadSelectionBtn = document.getElementById("offloadSelectionBtn");
  if (offloadSelectionBtn) {
    offloadSelectionBtn.addEventListener("click", openOffloadSelectionModal);
  }

  document.getElementById("closeModalBtn").addEventListener("click", () => {
    document.getElementById("confirmModal").classList.add("hidden");
  });
  document.getElementById("cancelModalBtn").addEventListener("click", () => {
    document.getElementById("confirmModal").classList.add("hidden");
  });
  document.getElementById("confirmRecycleBtn").addEventListener("click", executeRecycleCleanup);

  document.getElementById("closeRelocateModalBtn").addEventListener("click", () => {
    document.getElementById("relocateModal").classList.add("hidden");
  });
  document.getElementById("cancelRelocateBtn").addEventListener("click", () => {
    document.getElementById("relocateModal").classList.add("hidden");
  });
  document.getElementById("relocatePresetSelect").addEventListener("change", (e) => {
    if (e.target.value) {
      document.getElementById("relocateCustomPathInput").value = e.target.value;
      renderRelocatePreflightMapping();
    }
  });
  document.getElementById("relocateCustomPathInput").addEventListener("input", () => {
    renderRelocatePreflightMapping();
  });
  document.getElementById("browseRelocateFolderBtn").addEventListener("click", async () => {
    await browseRelocateFolder();
    renderRelocatePreflightMapping();
  });
  document.getElementById("confirmRelocateBtn").addEventListener("click", executeRelocateFolder);

  runScan();
});
