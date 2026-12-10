(() => {
  const STORAGE_KEY_MD = "handify_studio_markdown_v1";
  const STORAGE_KEY_CFG = "handify_studio_config_v1";

  const state = {
    defaultConfig: {},
    config: {},
    sampleMarkdown: "",
    presets: [],
    pageWidth: 1654,
    pageHeight: 2339,
    regions: [],
    selectedIds: new Set(),
    layoutMode: true,
    pageIndex: 0,
    totalPages: 1,
    docIndex: 0,
    splitH2: false,
    fastPreview: true,
    zoomMode: "fit",
    activePresetId: "clean_scan",
    abortCtrl: null,
    debounceTimer: null,
  };

  const $ = (id) => document.getElementById(id);
  const el = {
    version: $("app-version"),
    presetStrip: $("preset-strip"),
    editor: $("md-editor"),
    dropzone: $("editor-dropzone"),
    editorStats: $("editor-stats"),
    filename: $("export-filename"),
    chkSplitH2: $("chk-split-h2"),
    chkFastPreview: $("chk-fast-preview"),
    docSelect: $("doc-select"),
    btnPrevPage: $("btn-prev-page"),
    btnNextPage: $("btn-next-page"),
    btnLayoutMode: $("btn-layout-mode"),
    btnClearOverrides: $("btn-clear-overrides"),
    pageIndicator: $("page-indicator"),
    renderStatus: $("render-status"),
    canvasStage: $("canvas-stage"),
    paperFrame: $("paper-frame"),
    previewImg: $("preview-img"),
    interactiveLayer: $("interactive-layer"),
    marqueeBox: $("marquee-box"),
    floatingBar: $("floating-bar"),
    fbTitle: $("fb-title"),
    fbScaleVal: $("fb-scale-val"),
    renderOverlay: $("render-overlay"),
    cfgFont: $("cfg-font"),
    cfgCustomGlyph: $("cfg-custom_glyph_set"),
    cfgPostprocess: $("cfg-postprocess"),
    cfgSnapLines: $("cfg-snap_to_lines"),
    snapLinesRow: $("snap-lines-row"),
    cfgAutoFrac: $("cfg-auto_frac"),
    cfgImageMode: $("cfg-image_mode"),
    cfgSeed: $("cfg-seed"),
    cfgInkCustom: $("cfg-ink-custom"),
    inlineCustomColor: $("inline-custom-color"),
    glyphModal: $("glyph-modal"),
    glyphPackName: $("glyph-pack-name"),
    glyphPageNo: $("glyph-page-no"),
    glyphUploadMsg: $("glyph-upload-msg"),
    toast: $("toast"),
  };

  const SLIDER_KEYS = [
    "stroke_boldness",
    "ink_density",
    "elastic_warp",
    "slant_bias",
    "chaos",
    "size_jitter",
    "angle_jitter",
    "line_wave",
    "ink_variation",
    "typo_rate",
    "font_size",
    "line_spacing",
    "word_spacing",
    "aspect_x",
  ];
  const MARGIN_KEYS = ["margin_left", "margin_right", "margin_top", "margin_bottom"];

  let toastTimer = null;
  function showToast(msg, ms = 2600) {
    el.toast.textContent = msg;
    el.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.add("hidden"), ms);
  }

  function updateEditorStats() {
    const txt = el.editor.value;
    const chars = txt.replace(/\s/g, "").length;
    const lines = txt ? txt.split("\n").length : 0;
    el.editorStats.textContent = `${chars} 字 · ${lines} 行`;
  }

  function saveLocalState() {
    try {
      localStorage.setItem(STORAGE_KEY_MD, el.editor.value);
      localStorage.setItem(STORAGE_KEY_CFG, JSON.stringify(state.config));
    } catch (_) {}
  }

  function ensureOverrides() {
    if (!state.config.block_overrides || typeof state.config.block_overrides !== "object") {
      state.config.block_overrides = {};
    }
    return state.config.block_overrides;
  }

  function refreshOverridesButton() {
    const ov = ensureOverrides();
    const hasAny = Object.keys(ov).length > 0;
    el.btnClearOverrides.classList.toggle("hidden", !hasAny);
  }

  function applyZoom() {
    const stageH = el.canvasStage.clientHeight - 56;
    const stageW = el.canvasStage.clientWidth - 56;
    const aspect = state.pageWidth / state.pageHeight;

    let targetW;
    if (state.zoomMode === "fit") {
      const wByH = Math.max(320, stageH * aspect);
      targetW = Math.min(wByH, Math.max(320, stageW));
    } else {
      targetW = Math.round(740 * state.zoomMode);
    }
    el.paperFrame.style.width = `${Math.round(targetW)}px`;

    document.querySelectorAll("[data-zoom]").forEach((btn) => {
      const z = btn.dataset.zoom;
      const isActive = (z === "fit" && state.zoomMode === "fit") || (z !== "fit" && Number(z) === state.zoomMode);
      btn.classList.toggle("active", isActive);
    });
    renderRegionOverlays();
  }

  function formatSliderVal(key, val) {
    const num = Number(val);
    if (key === "slant_bias") return `${num > 0 ? "+" : ""}${num.toFixed(1)}°`;
    if (key === "typo_rate") return `${(num * 100).toFixed(1)}%`;
    if (key === "line_spacing") return num.toFixed(0);
    if (key === "font_size" || key === "word_spacing") return num.toFixed(1);
    return num.toFixed(2);
  }

  function syncControlsFromConfig() {
    const cfg = state.config;
    document.querySelectorAll(".paper-card").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.paper === cfg.paper_type);
    });
    el.snapLinesRow.style.opacity = cfg.paper_type === "lined" ? "1" : "0.45";
    el.cfgSnapLines.checked = !!cfg.snap_to_lines;
    el.cfgPostprocess.value = cfg.postprocess || "scan";
    el.cfgFont.value = cfg.font || "yozai";
    el.cfgCustomGlyph.value = cfg.custom_glyph_set || "";
    el.cfgAutoFrac.checked = cfg.auto_frac !== false;
    el.cfgImageMode.value = cfg.image_mode || "sketch";
    el.cfgSeed.value = cfg.seed ?? 2026;

    let matchedPreset = false;
    document.querySelectorAll(".swatch[data-ink]").forEach((btn) => {
      const hit = btn.dataset.ink === cfg.ink_color;
      if (hit) matchedPreset = true;
      btn.classList.toggle("active", hit);
    });
    const customWrap = el.cfgInkCustom.parentElement;
    customWrap.classList.toggle("active", !matchedPreset);
    if (!matchedPreset && typeof cfg.ink_color === "string" && cfg.ink_color.startsWith("#")) {
      el.cfgInkCustom.value = cfg.ink_color;
    }

    SLIDER_KEYS.forEach((k) => {
      const inp = $(`cfg-${k}`);
      const valEl = $(`val-${k}`);
      if (!inp || !valEl || cfg[k] === undefined) return;
      inp.value = cfg[k];
      valEl.textContent = formatSliderVal(k, cfg[k]);
    });

    MARGIN_KEYS.forEach((k) => {
      const inp = $(`cfg-${k}`);
      if (inp && cfg[k] !== undefined) inp.value = cfg[k];
    });

    document.querySelectorAll(".preset-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.presetId === state.activePresetId);
    });

    refreshOverridesButton();
  }

  function scheduleRender(delayMs = 340) {
    saveLocalState();
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(() => renderPreview(), delayMs);
  }

  // ============================================================
  // 交互画布：热区框选、直接拖拽位移、拖拽角标缩放与悬浮微调条
  // ============================================================

  function getCanvasScale() {
    const rect = el.paperFrame.getBoundingClientRect();
    return rect.width / state.pageWidth;
  }

  function updateFloatingBar() {
    if (!state.layoutMode || state.selectedIds.size === 0) {
      el.floatingBar.classList.add("hidden");
      return;
    }
    const selRegions = state.regions.filter((r) => state.selectedIds.has(r.block_id));
    if (selRegions.length === 0) {
      el.floatingBar.classList.add("hidden");
      return;
    }

    const sc = getCanvasScale();
    let minX = Infinity, minY = Infinity, maxX = -Infinity;
    selRegions.forEach((r) => {
      minX = Math.min(minX, r.x);
      minY = Math.min(minY, r.y);
      maxX = Math.max(maxX, r.x + r.w);
    });

    el.fbTitle.textContent = selRegions.length === 1 ? selRegions[0].label : `已框选 ${selRegions.length} 项`;
    const ov = ensureOverrides();
    const firstScale = Number(ov[String(selRegions[0].block_id)]?.scale ?? 1.0);
    el.fbScaleVal.textContent = `${Math.round(firstScale * 100)}%`;

    el.floatingBar.classList.remove("hidden");
    const barW = el.floatingBar.offsetWidth || 340;
    const frameW = el.paperFrame.clientWidth;
    const leftPx = Math.max(6, Math.min(frameW - barW - 6, ((minX + maxX) * 0.5) * sc - barW * 0.5));
    const topPx = Math.max(8, minY * sc - 42);
    el.floatingBar.style.left = `${Math.round(leftPx)}px`;
    el.floatingBar.style.top = `${Math.round(topPx)}px`;
  }

  function renderRegionOverlays() {
    el.interactiveLayer.classList.toggle("disabled", !state.layoutMode);
    // 清除旧热区节点但保留 marqueeBox
    Array.from(el.interactiveLayer.children).forEach((ch) => {
      if (ch !== el.marqueeBox) ch.remove();
    });
    if (!state.layoutMode) {
      el.floatingBar.classList.add("hidden");
      return;
    }

    const sc = getCanvasScale();
    if (!sc || sc <= 0) return;

    state.regions.forEach((reg) => {
      const box = document.createElement("div");
      box.className = "region-box" + (state.selectedIds.has(reg.block_id) ? " selected" : "");
      box.dataset.blockId = String(reg.block_id);
      box.style.left = `${reg.x * sc}px`;
      box.style.top = `${reg.y * sc}px`;
      box.style.width = `${reg.w * sc}px`;
      box.style.height = `${reg.h * sc}px`;

      const tag = document.createElement("div");
      tag.className = "region-tag";
      tag.textContent = reg.label;
      box.appendChild(tag);

      const handle = document.createElement("div");
      handle.className = "resize-handle";
      handle.title = "拖动缩放该元素大小";
      box.appendChild(handle);

      // 缩放手柄拖动
      handle.addEventListener("mousedown", (e) => {
        e.stopPropagation();
        e.preventDefault();
        state.selectedIds = new Set([reg.block_id]);
        updateFloatingBar();

        const startX = e.clientX;
        const startY = e.clientY;
        const ov = ensureOverrides();
        const bid = String(reg.block_id);
        const origScale = Number(ov[bid]?.scale ?? 1.0);
        const origW = reg.w * sc;
        const origH = reg.h * sc;

        function onMove(ev) {
          const dx = ev.clientX - startX;
          const dy = ev.clientY - startY;
          const ratio = Math.max(0.55, Math.min(1.85, (origW + dx * 0.8 + dy * 0.4) / Math.max(40, origW)));
          const newScale = Number((origScale * (ratio / 1.0)).toFixed(2));
          const clamped = Math.max(0.55, Math.min(1.85, newScale));
          box.style.width = `${origW * (clamped / origScale)}px`;
          box.style.height = `${origH * (clamped / origScale)}px`;
          el.fbScaleVal.textContent = `${Math.round(clamped * 100)}%`;
          box.dataset.pendingScale = String(clamped);
        }

        function onUp() {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          if (box.dataset.pendingScale) {
            ov[bid] = { ...(ov[bid] || {}), scale: Number(box.dataset.pendingScale) };
            delete box.dataset.pendingScale;
            refreshOverridesButton();
            scheduleRender(60);
          }
        }
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });

      // 点击选中 & 拖动移动位置
      box.addEventListener("mousedown", (e) => {
        if (e.target === handle) return;
        e.stopPropagation();
        e.preventDefault();

        if (e.shiftKey || e.ctrlKey) {
          if (state.selectedIds.has(reg.block_id)) state.selectedIds.delete(reg.block_id);
          else state.selectedIds.add(reg.block_id);
        } else if (!state.selectedIds.has(reg.block_id)) {
          state.selectedIds = new Set([reg.block_id]);
        }

        // 同步高亮选中框
        el.interactiveLayer.querySelectorAll(".region-box").forEach((b) => {
          b.classList.toggle("selected", state.selectedIds.has(Number(b.dataset.blockId)));
        });
        updateFloatingBar();

        const startX = e.clientX;
        const startY = e.clientY;
        const curSc = getCanvasScale();
        const selectedEls = Array.from(el.interactiveLayer.querySelectorAll(".region-box.selected"));
        let moved = false;

        function onMove(ev) {
          const pxDx = ev.clientX - startX;
          const pxDy = ev.clientY - startY;
          if (Math.hypot(pxDx, pxDy) > 3) moved = true;
          if (!moved) return;
          selectedEls.forEach((sb) => {
            sb.classList.add("dragging");
            sb.style.transform = `translate(${pxDx}px, ${pxDy}px)`;
          });
          el.floatingBar.classList.add("hidden");
        }

        function onUp(ev) {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          selectedEls.forEach((sb) => {
            sb.classList.remove("dragging");
            sb.style.transform = "";
          });
          if (moved) {
            const deltaA4X = Math.round((ev.clientX - startX) / curSc);
            const deltaA4Y = Math.round((ev.clientY - startY) / curSc);
            const ov = ensureOverrides();
            state.selectedIds.forEach((idNum) => {
              const bid = String(idNum);
              const prev = ov[bid] || {};
              ov[bid] = {
                ...prev,
                dx: Math.round((Number(prev.dx) || 0) + deltaA4X),
                dy: Math.round((Number(prev.dy) || 0) + deltaA4Y),
              };
            });
            refreshOverridesButton();
            scheduleRender(40);
          } else {
            updateFloatingBar();
          }
        }
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });

      el.interactiveLayer.appendChild(box);
    });

    updateFloatingBar();
  }

  function setupMarqueeSelect() {
    el.interactiveLayer.addEventListener("mousedown", (e) => {
      if (!state.layoutMode || e.target !== el.interactiveLayer) return;
      e.preventDefault();
      const frameRect = el.paperFrame.getBoundingClientRect();
      const sx = e.clientX - frameRect.left;
      const sy = e.clientY - frameRect.top;
      let dragged = false;

      el.marqueeBox.classList.remove("hidden");
      el.marqueeBox.style.left = `${sx}px`;
      el.marqueeBox.style.top = `${sy}px`;
      el.marqueeBox.style.width = "0px";
      el.marqueeBox.style.height = "0px";

      function onMove(ev) {
        const cx = Math.max(0, Math.min(frameRect.width, ev.clientX - frameRect.left));
        const cy = Math.max(0, Math.min(frameRect.height, ev.clientY - frameRect.top));
        const x0 = Math.min(sx, cx), y0 = Math.min(sy, cy);
        const w = Math.abs(cx - sx), h = Math.abs(cy - sy);
        if (w > 4 || h > 4) dragged = true;
        el.marqueeBox.style.left = `${x0}px`;
        el.marqueeBox.style.top = `${y0}px`;
        el.marqueeBox.style.width = `${w}px`;
        el.marqueeBox.style.height = `${h}px`;
      }

      function onUp(ev) {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        el.marqueeBox.classList.add("hidden");

        if (!dragged) {
          state.selectedIds.clear();
          renderRegionOverlays();
          return;
        }
        const cx = Math.max(0, Math.min(frameRect.width, ev.clientX - frameRect.left));
        const cy = Math.max(0, Math.min(frameRect.height, ev.clientY - frameRect.top));
        const sc = getCanvasScale();
        const mx0 = Math.min(sx, cx) / sc, my0 = Math.min(sy, cy) / sc;
        const mx1 = Math.max(sx, cx) / sc, my1 = Math.max(sy, cy) / sc;

        const hitIds = new Set();
        state.regions.forEach((r) => {
          const rx1 = r.x + r.w, ry1 = r.y + r.h;
          if (r.x <= mx1 && rx1 >= mx0 && r.y <= my1 && ry1 >= my0) {
            hitIds.add(r.block_id);
          }
        });
        state.selectedIds = hitIds;
        renderRegionOverlays();
      }

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  }

  // ============================================================
  // 左侧编辑器：鼠标选中文字改颜色 / 下划线 / 字号
  // ============================================================

  function wrapEditorSelection(openTag, closeTag, stripRegex = null) {
    const ta = el.editor;
    const start = ta.selectionStart ?? 0;
    const end = ta.selectionEnd ?? 0;
    if (start === end) {
      showToast("请先在左侧编辑器中用鼠标选中一段文字");
      return;
    }
    let selected = ta.value.slice(start, end);
    if (stripRegex) {
      selected = selected.replace(stripRegex, "$1");
    }
    const replacement = openTag + selected + closeTag;
    ta.value = ta.value.slice(0, start) + replacement + ta.value.slice(end);
    ta.focus();
    ta.selectionStart = start;
    ta.selectionEnd = start + replacement.length;
    updateEditorStats();
    scheduleRender(160);
  }

  function highlightEditorLines(startLine, endLine) {
    const lines = el.editor.value.split("\n");
    let charStart = 0;
    for (let i = 0; i < Math.max(0, startLine - 1) && i < lines.length; i++) {
      charStart += lines[i].length + 1;
    }
    let charEnd = charStart;
    for (let i = Math.max(0, startLine - 1); i < Math.min(lines.length, endLine); i++) {
      charEnd += lines[i].length + 1;
    }
    el.editor.focus();
    el.editor.selectionStart = charStart;
    el.editor.selectionEnd = Math.max(charStart, charEnd - 1);
    const ratio = Math.max(0, (startLine - 3) / Math.max(1, lines.length));
    el.editor.scrollTop = el.editor.scrollHeight * ratio;
  }

  // ============================================================
  // 预览渲染与导出请求
  // ============================================================

  async function renderPreview() {
    if (state.abortCtrl) state.abortCtrl.abort();
    state.abortCtrl = new AbortController();

    el.renderOverlay.classList.remove("hidden");
    el.renderStatus.textContent = "渲染中…";

    try {
      const resp = await fetch("/api/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: state.abortCtrl.signal,
        body: JSON.stringify({
          markdown: el.editor.value,
          config: state.config,
          page_index: state.pageIndex,
          doc_index: state.docIndex,
          split_h2: state.splitH2,
          fast_preview: state.fastPreview,
          preview_width: state.fastPreview ? 1050 : 1400,
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();

      state.totalPages = data.total_pages;
      state.pageIndex = data.page_index;
      state.docIndex = data.doc_index;
      state.pageWidth = data.page_width || 1654;
      state.pageHeight = data.page_height || 2339;
      state.regions = data.regions || [];

      el.previewImg.src = data.image_data_url;
      el.pageIndicator.textContent = `第 ${state.pageIndex + 1} / ${state.totalPages} 页`;
      el.btnPrevPage.disabled = state.pageIndex <= 0;
      el.btnNextPage.disabled = state.pageIndex >= state.totalPages - 1;
      el.renderStatus.textContent = `${data.render_ms} ms`;

      if (state.splitH2 && data.docs && data.docs.length > 1) {
        el.docSelect.classList.remove("hidden");
        el.docSelect.innerHTML = data.docs.map((d) => `<option value="${d.index}">${d.name}</option>`).join("");
        el.docSelect.value = String(state.docIndex);
      } else {
        el.docSelect.classList.add("hidden");
      }
      applyZoom();
    } catch (err) {
      if (err.name === "AbortError") return;
      el.renderStatus.textContent = "渲染失败";
      showToast(`预览渲染出错：${err.message}`);
    } finally {
      el.renderOverlay.classList.add("hidden");
    }
  }

  async function triggerExport(endpoint, btnEl, label) {
    const oldText = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = "导出中…";
    showToast(`正在生成 200 DPI 高清 ${label}（含全部手动微调）…`, 6000);

    try {
      const resp = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          markdown: el.editor.value,
          config: state.config,
          filename: el.filename.value.trim() || "手写作业",
          page_index: state.pageIndex,
          doc_index: state.docIndex,
          split_h2: state.splitH2,
        }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const blob = await resp.blob();
      const cd = resp.headers.get("Content-Disposition") || "";
      let dlName = `${el.filename.value.trim() || "handify"}.${label.toLowerCase()}`;
      const matchUtf8 = cd.match(/filename\*=UTF-8''([^;]+)/i);
      if (matchUtf8) dlName = decodeURIComponent(matchUtf8[1]);

      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = dlName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`已导出：${dlName}`);
    } catch (err) {
      showToast(`导出失败：${err.message}`);
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = oldText;
    }
  }

  function insertAtCursor(snippet) {
    const ta = el.editor;
    const start = ta.selectionStart ?? ta.value.length;
    const end = ta.selectionEnd ?? ta.value.length;
    const realSnippet = snippet.replace(/\\n/g, "\n");
    ta.value = ta.value.slice(0, start) + realSnippet + ta.value.slice(end);
    ta.focus();
    ta.selectionStart = ta.selectionEnd = start + realSnippet.length;
    updateEditorStats();
    scheduleRender(240);
  }

  async function loadDocumentFile(file) {
    const low = file.name.toLowerCase();
    if (/\.(docx|pdf|png|jpe?g|webp|bmp)$/.test(low)) {
      const hint = low.endsWith(".pdf")
        ? `正在解析/识别 PDF：${file.name}（扫描件将自动触发离线 OCR）…`
        : low.endsWith(".docx")
          ? `正在解析 Word 文档：${file.name}…`
          : `正在离线 OCR 识别笔记图片：${file.name}…`;
      showToast(hint, 12000);

      const form = new FormData();
      form.append("file", file);
      try {
        const resp = await fetch("/api/import-doc", { method: "POST", body: form });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || "导入失败");
        el.editor.value = data.markdown || "";
        if (data.filename) el.filename.value = data.filename;
        state.config.block_overrides = {};
        state.selectedIds.clear();
        state.pageIndex = 0;
        state.docIndex = 0;
        updateEditorStats();
        refreshOverridesButton();

        const info = data.info || {};
        if (info.mode === "ocr_pdf") {
          showToast(`离线 OCR 识别完成：共 ${info.page_count} 页扫描版 PDF`, 3500);
        } else if (info.mode === "hybrid_pdf") {
          showToast(`混合 PDF 导入完成：电子 ${info.digital_pages} 页 + OCR ${info.ocr_pages} 页`, 3500);
        } else if (info.mode === "digital_pdf") {
          showToast(`已导入电子版 PDF（共 ${info.page_count} 页）`, 3000);
        } else if (info.mode === "ocr_image") {
          showToast(`离线 OCR 识别图片完成：${file.name}`, 3000);
        } else {
          showToast(`已导入文档：${file.name}`);
        }
        renderPreview();
      } catch (err) {
        showToast(`文档导入失败：${err.message}`, 4500);
      }
      return;
    }

    const reader = new FileReader();
    reader.onload = () => {
      el.editor.value = String(reader.result || "");
      const stem = file.name.replace(/\.[^.]+$/, "");
      if (stem) el.filename.value = stem;
      state.config.block_overrides = {};
      state.selectedIds.clear();
      state.pageIndex = 0;
      state.docIndex = 0;
      updateEditorStats();
      refreshOverridesButton();
      showToast(`已导入文稿：${file.name}`);
      renderPreview();
    };
    reader.readAsText(file, "utf-8");
  }

  async function uploadAssetFile(file) {
    const form = new FormData();
    form.append("file", file);
    try {
      const resp = await fetch("/api/upload-asset", { method: "POST", body: form });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "上传失败");
      insertAtCursor(`\n${data.markdown_snippet}\n`);
      showToast(`已插入手绘线稿插图：${data.filename}`);
    } catch (err) {
      showToast(`插图上传失败：${err.message}`);
    }
  }

  function populateCustomGlyphDropdown(sets) {
    const cur = state.config.custom_glyph_set || "";
    const opts = ['<option value="">未启用（仅用基础字库）</option>'];
    (sets || []).forEach((s) => {
      opts.push(`<option value="${s.name}">${s.name}（已收录 ${s.count} 字）</option>`);
    });
    el.cfgCustomGlyph.innerHTML = opts.join("");
    el.cfgCustomGlyph.value = cur;
  }

  function bindEvents() {
    el.editor.addEventListener("input", () => {
      updateEditorStats();
      scheduleRender(420);
    });

    el.editor.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        renderPreview();
      }
    });

    // 方向键微调选中块位置
    window.addEventListener("keydown", (e) => {
      if (!state.layoutMode || state.selectedIds.size === 0) return;
      if (document.activeElement === el.editor || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
      const step = e.shiftKey ? 16 : 4;
      let dx = 0, dy = 0;
      if (e.key === "ArrowLeft") dx = -step;
      else if (e.key === "ArrowRight") dx = step;
      else if (e.key === "ArrowUp") dy = -step;
      else if (e.key === "ArrowDown") dy = step;
      else return;

      e.preventDefault();
      const ov = ensureOverrides();
      state.selectedIds.forEach((idNum) => {
        const bid = String(idNum);
        const prev = ov[bid] || {};
        ov[bid] = { ...prev, dx: (Number(prev.dx) || 0) + dx, dy: (Number(prev.dy) || 0) + dy };
      });
      refreshOverridesButton();
      scheduleRender(120);
    });

    // 左侧局部样式按钮
    const COLOR_STRIP_RE = /\[(?:red|blue|black|green|purple|crimson|blue_black|dark_blue|color=[^\]]+)\]([\s\S]*?)\[\/(?:red|blue|black|green|purple|crimson|blue_black|dark_blue|color)\]/g;
    document.querySelectorAll("[data-inline-color]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const c = btn.dataset.inlineColor;
        wrapEditorSelection(`[${c}]`, `[/${c}]`, COLOR_STRIP_RE);
      });
    });

    el.inlineCustomColor.addEventListener("change", () => {
      const hex = el.inlineCustomColor.value;
      wrapEditorSelection(`[color=${hex}]`, `[/color]`, COLOR_STRIP_RE);
    });

    document.querySelectorAll("[data-inline-wrap]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tag = btn.dataset.inlineWrap;
        wrapEditorSelection(`[${tag}]`, `[/${tag}]`);
      });
    });

    document.querySelectorAll("[data-inline-size]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sz = btn.dataset.inlineSize;
        wrapEditorSelection(`[size=${sz}]`, `[/size]`);
      });
    });

    $("btn-clear-inline-style").addEventListener("click", () => {
      const ta = el.editor;
      const start = ta.selectionStart ?? 0;
      const end = ta.selectionEnd ?? 0;
      if (start === end) {
        showToast("请先选中需要清除样式的文字");
        return;
      }
      const cleaned = ta.value
        .slice(start, end)
        .replace(/\[\/?(?:red|blue|black|green|purple|crimson|blue_black|dark_blue|color|u|ru|wave|size)(?:=[^\]]+)?\]/g, "");
      ta.value = ta.value.slice(0, start) + cleaned + ta.value.slice(end);
      ta.focus();
      ta.selectionStart = start;
      ta.selectionEnd = start + cleaned.length;
      updateEditorStats();
      scheduleRender(120);
    });

    // 悬浮微调条按钮
    document.querySelectorAll("[data-blk-color]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const col = btn.dataset.blkColor;
        const ov = ensureOverrides();
        state.selectedIds.forEach((idNum) => {
          const bid = String(idNum);
          ov[bid] = { ...(ov[bid] || {}), color: col };
        });
        refreshOverridesButton();
        scheduleRender(40);
      });
    });

    $("fb-ul-toggle").addEventListener("click", () => {
      const ov = ensureOverrides();
      const firstId = String(Array.from(state.selectedIds)[0]);
      const cur = ov[firstId]?.underline || "";
      const next = cur === "" ? "red" : cur === "red" ? "single" : cur === "single" ? "wave" : "";
      state.selectedIds.forEach((idNum) => {
        const bid = String(idNum);
        ov[bid] = { ...(ov[bid] || {}), underline: next };
      });
      refreshOverridesButton();
      scheduleRender(40);
    });

    function nudgeSelectedScale(delta) {
      const ov = ensureOverrides();
      state.selectedIds.forEach((idNum) => {
        const bid = String(idNum);
        const cur = Number(ov[bid]?.scale ?? 1.0);
        ov[bid] = { ...(ov[bid] || {}), scale: Number(Math.max(0.55, Math.min(1.85, cur + delta)).toFixed(2)) };
      });
      refreshOverridesButton();
      scheduleRender(40);
    }

    $("fb-scale-down").addEventListener("click", () => nudgeSelectedScale(-0.08));
    $("fb-scale-up").addEventListener("click", () => nudgeSelectedScale(0.08));

    $("fb-locate").addEventListener("click", () => {
      const firstId = Array.from(state.selectedIds)[0];
      const reg = state.regions.find((r) => r.block_id === firstId);
      if (reg) {
        highlightEditorLines(reg.src_start_line, reg.src_end_line);
        showToast(`已定位到第 ${reg.src_start_line} 行源码`);
      }
    });

    $("fb-reset").addEventListener("click", () => {
      const ov = ensureOverrides();
      state.selectedIds.forEach((idNum) => delete ov[String(idNum)]);
      refreshOverridesButton();
      scheduleRender(40);
    });

    el.btnLayoutMode.addEventListener("click", () => {
      state.layoutMode = !state.layoutMode;
      el.btnLayoutMode.classList.toggle("active", state.layoutMode);
      if (!state.layoutMode) state.selectedIds.clear();
      renderRegionOverlays();
    });

    el.btnClearOverrides.addEventListener("click", () => {
      state.config.block_overrides = {};
      state.selectedIds.clear();
      refreshOverridesButton();
      renderPreview();
      showToast("已还原全部手动排版微调");
    });

    // 拖拽文件到编辑器
    ["dragenter", "dragover"].forEach((ev) => {
      el.dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        el.dropzone.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      el.dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        el.dropzone.classList.remove("drag-over");
      });
    });
    el.dropzone.addEventListener("drop", (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (!file) return;
      const low = file.name.toLowerCase();
      if (/\.(svg|png|jpe?g|webp|bmp)$/.test(low)) {
        uploadAssetFile(file);
      } else {
        loadDocumentFile(file);
      }
    });

    $("file-md-input").addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) loadDocumentFile(f);
      e.target.value = "";
    });

    $("file-svg-input").addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (f) uploadAssetFile(f);
      e.target.value = "";
    });

    document.querySelectorAll(".chip[data-snippet]").forEach((btn) => {
      btn.addEventListener("click", () => insertAtCursor(btn.dataset.snippet));
    });

    $("btn-load-sample").addEventListener("click", () => {
      el.editor.value = state.sampleMarkdown;
      state.config.block_overrides = {};
      state.selectedIds.clear();
      state.pageIndex = 0;
      state.docIndex = 0;
      updateEditorStats();
      refreshOverridesButton();
      renderPreview();
      showToast("已恢复内置示例文稿");
    });

    $("btn-clear-editor").addEventListener("click", () => {
      el.editor.value = "";
      state.config.block_overrides = {};
      state.selectedIds.clear();
      state.pageIndex = 0;
      updateEditorStats();
      refreshOverridesButton();
      renderPreview();
    });

    $("btn-render-now").addEventListener("click", () => renderPreview());

    el.chkSplitH2.addEventListener("change", () => {
      state.splitH2 = el.chkSplitH2.checked;
      state.docIndex = 0;
      state.pageIndex = 0;
      state.selectedIds.clear();
      renderPreview();
    });

    el.docSelect.addEventListener("change", () => {
      state.docIndex = Number(el.docSelect.value);
      state.pageIndex = 0;
      state.selectedIds.clear();
      renderPreview();
    });

    el.chkFastPreview.addEventListener("change", () => {
      state.fastPreview = el.chkFastPreview.checked;
      renderPreview();
    });

    el.btnPrevPage.addEventListener("click", () => {
      if (state.pageIndex > 0) {
        state.pageIndex -= 1;
        state.selectedIds.clear();
        renderPreview();
      }
    });

    el.btnNextPage.addEventListener("click", () => {
      if (state.pageIndex < state.totalPages - 1) {
        state.pageIndex += 1;
        state.selectedIds.clear();
        renderPreview();
      }
    });

    document.querySelectorAll("[data-zoom]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.zoomMode = btn.dataset.zoom === "fit" ? "fit" : Number(btn.dataset.zoom);
        applyZoom();
      });
    });

    el.canvasStage.addEventListener(
      "wheel",
      (e) => {
        if (!e.ctrlKey) return;
        e.preventDefault();
        const base = state.zoomMode === "fit" ? 0.9 : state.zoomMode;
        const next = Math.max(0.45, Math.min(2.0, base + (e.deltaY < 0 ? 0.1 : -0.1)));
        state.zoomMode = Number(next.toFixed(2));
        applyZoom();
      },
      { passive: false }
    );

    window.addEventListener("resize", () => {
      if (state.zoomMode === "fit") applyZoom();
      else renderRegionOverlays();
    });

    $("btn-reroll-seed").addEventListener("click", () => {
      state.config.seed = Math.floor(Math.random() * 90000) + 1000;
      el.cfgSeed.value = state.config.seed;
      scheduleRender(50);
    });

    document.querySelectorAll(".paper-card").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.config.paper_type = btn.dataset.paper;
        state.activePresetId = "";
        syncControlsFromConfig();
        scheduleRender(100);
      });
    });

    el.cfgSnapLines.addEventListener("change", () => {
      state.config.snap_to_lines = el.cfgSnapLines.checked;
      scheduleRender(100);
    });

    el.cfgPostprocess.addEventListener("change", () => {
      state.config.postprocess = el.cfgPostprocess.value;
      state.activePresetId = "";
      syncControlsFromConfig();
      scheduleRender(100);
    });

    el.cfgFont.addEventListener("change", () => {
      state.config.font = el.cfgFont.value;
      state.activePresetId = "";
      syncControlsFromConfig();
      scheduleRender(100);
    });

    el.cfgCustomGlyph.addEventListener("change", () => {
      state.config.custom_glyph_set = el.cfgCustomGlyph.value;
      scheduleRender(100);
    });

    document.querySelectorAll(".swatch[data-ink]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.config.ink_color = btn.dataset.ink;
        state.activePresetId = "";
        syncControlsFromConfig();
        scheduleRender(100);
      });
    });

    el.cfgInkCustom.addEventListener("input", () => {
      state.config.ink_color = el.cfgInkCustom.value;
      state.activePresetId = "";
      syncControlsFromConfig();
      scheduleRender(200);
    });

    SLIDER_KEYS.forEach((k) => {
      const inp = $(`cfg-${k}`);
      if (!inp) return;
      inp.addEventListener("input", () => {
        state.config[k] = Number(inp.value);
        state.activePresetId = "";
        syncControlsFromConfig();
        scheduleRender(220);
      });
    });

    MARGIN_KEYS.forEach((k) => {
      const inp = $(`cfg-${k}`);
      if (!inp) return;
      inp.addEventListener("change", () => {
        state.config[k] = Number(inp.value);
        scheduleRender(180);
      });
    });

    el.cfgSeed.addEventListener("change", () => {
      state.config.seed = Number(el.cfgSeed.value) || 2026;
      scheduleRender(120);
    });

    el.cfgAutoFrac.addEventListener("change", () => {
      state.config.auto_frac = el.cfgAutoFrac.checked;
      scheduleRender(120);
    });

    el.cfgImageMode.addEventListener("change", () => {
      state.config.image_mode = el.cfgImageMode.value;
      scheduleRender(120);
    });

    $("btn-reset-config").addEventListener("click", () => {
      state.config = { ...state.defaultConfig, block_overrides: {} };
      state.activePresetId = "clean_scan";
      state.selectedIds.clear();
      syncControlsFromConfig();
      renderPreview();
      showToast("已重置全部参数与排版微调");
    });

    // 个人高频真迹工坊弹窗
    $("btn-open-glyph-modal").addEventListener("click", () => {
      el.glyphUploadMsg.textContent = "";
      el.glyphModal.classList.remove("hidden");
    });
    $("btn-close-glyph-modal").addEventListener("click", () => el.glyphModal.classList.add("hidden"));
    el.glyphModal.addEventListener("click", (e) => {
      if (e.target === el.glyphModal) el.glyphModal.classList.add("hidden");
    });

    $("file-glyph-upload").addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      e.target.value = "";
      if (!f) return;
      const form = new FormData();
      form.append("file", f);
      form.append("pack_name", el.glyphPackName.value.trim() || "我的真迹");
      form.append("page_no", el.glyphPageNo.value);
      el.glyphUploadMsg.textContent = "正在自动定位网格并提取手写真迹…";
      try {
        const resp = await fetch("/api/glyphs/ingest", { method: "POST", body: form });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || "提取失败");
        el.glyphUploadMsg.textContent = `提取成功！本页入库 ${data.extracted_this_page} 个字，真迹库「${data.pack_name}」累计共 ${data.total_chars} 字。`;
        populateCustomGlyphDropdown(data.custom_glyph_sets);
        state.config.custom_glyph_set = data.pack_name;
        el.cfgCustomGlyph.value = data.pack_name;
        renderPreview();
        showToast(`已启用个人真迹库：${data.pack_name}`);
      } catch (err) {
        el.glyphUploadMsg.textContent = `提取失败：${err.message}`;
      }
    });

    $("btn-export-png").addEventListener("click", (e) => triggerExport("/api/export/png", e.currentTarget, "PNG"));
    $("btn-export-pdf").addEventListener("click", (e) => triggerExport("/api/export/pdf", e.currentTarget, "PDF"));
    $("btn-export-zip").addEventListener("click", (e) => triggerExport("/api/export/zip", e.currentTarget, "ZIP"));

    setupMarqueeSelect();
  }

  async function init() {
    try {
      const resp = await fetch("/api/meta");
      const meta = await resp.json();
      el.version.textContent = `v${meta.version}`;
      state.pageWidth = meta.page_width || 1654;
      state.pageHeight = meta.page_height || 2339;
      state.defaultConfig = { ...meta.default_config };
      state.sampleMarkdown = meta.sample_markdown || "";
      state.presets = meta.presets || [];

      el.cfgFont.innerHTML = (meta.fonts || [])
        .map((f) => `<option value="${f.id}">${f.label}</option>`)
        .join("");

      el.presetStrip.innerHTML = state.presets
        .map((p) => `<button class="preset-pill" data-preset-id="${p.id}" title="${p.desc}">${p.name}</button>`)
        .join("");

      el.presetStrip.querySelectorAll(".preset-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          const preset = state.presets.find((p) => p.id === btn.dataset.presetId);
          if (!preset) return;
          state.config = { ...state.config, ...preset.config };
          state.activePresetId = preset.id;
          syncControlsFromConfig();
          renderPreview();
          showToast(`已切换预设：${preset.name}`);
        });
      });

      const cachedMd = localStorage.getItem(STORAGE_KEY_MD);
      const cachedCfg = localStorage.getItem(STORAGE_KEY_CFG);
      el.editor.value = cachedMd !== null && cachedMd.trim().length > 0 ? cachedMd : state.sampleMarkdown;
      state.config = cachedCfg
        ? { ...state.defaultConfig, ...JSON.parse(cachedCfg) }
        : { ...state.defaultConfig };
      ensureOverrides();
      populateCustomGlyphDropdown(meta.custom_glyph_sets);

      updateEditorStats();
      syncControlsFromConfig();
      bindEvents();
      await renderPreview();
    } catch (err) {
      showToast(`初始化失败：${err.message}`, 5000);
    }
  }

  init();
})();
