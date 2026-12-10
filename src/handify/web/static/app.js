(() => {
  const STORAGE_KEY_MD = "handify_studio_markdown_v1";
  const STORAGE_KEY_CFG = "handify_studio_config_v1";

  const state = {
    defaultConfig: {},
    config: {},
    sampleMarkdown: "",
    presets: [],
    pageIndex: 0,
    totalPages: 1,
    docIndex: 0,
    splitH2: false,
    fastPreview: true,
    zoomMode: "fit", // 'fit' | number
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
    pageIndicator: $("page-indicator"),
    renderStatus: $("render-status"),
    canvasStage: $("canvas-stage"),
    paperFrame: $("paper-frame"),
    previewImg: $("preview-img"),
    renderOverlay: $("render-overlay"),
    cfgFont: $("cfg-font"),
    cfgPostprocess: $("cfg-postprocess"),
    cfgSnapLines: $("cfg-snap_to_lines"),
    snapLinesRow: $("snap-lines-row"),
    cfgAutoFrac: $("cfg-auto_frac"),
    cfgImageMode: $("cfg-image_mode"),
    cfgSeed: $("cfg-seed"),
    cfgInkCustom: $("cfg-ink-custom"),
    toast: $("toast"),
  };

  const SLIDER_KEYS = ["ink_density", "font_size", "line_spacing", "word_spacing", "aspect_x", "chaos"];
  const MARGIN_KEYS = ["margin_left", "margin_right", "margin_top", "margin_bottom"];

  let toastTimer = null;
  function showToast(msg, ms = 2400) {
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

  function applyZoom() {
    const stageH = el.canvasStage.clientHeight - 52;
    const stageW = el.canvasStage.clientWidth - 56;
    const aspect = 1654 / 2339;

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
  }

  function syncControlsFromConfig() {
    const cfg = state.config;
    // 纸张卡片
    document.querySelectorAll(".paper-card").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.paper === cfg.paper_type);
    });
    el.snapLinesRow.style.opacity = cfg.paper_type === "lined" ? "1" : "0.45";
    el.cfgSnapLines.checked = !!cfg.snap_to_lines;
    el.cfgPostprocess.value = cfg.postprocess || "scan";
    el.cfgFont.value = cfg.font || "yozai";
    el.cfgAutoFrac.checked = cfg.auto_frac !== false;
    el.cfgImageMode.value = cfg.image_mode || "sketch";
    el.cfgSeed.value = cfg.seed ?? 2026;

    // 墨水色板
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
      if (!inp || !valEl) return;
      inp.value = cfg[k];
      const decimals = k === "line_spacing" ? 0 : (k === "font_size" || k === "word_spacing" ? 1 : 2);
      valEl.textContent = Number(cfg[k]).toFixed(decimals);
    });

    MARGIN_KEYS.forEach((k) => {
      const inp = $(`cfg-${k}`);
      if (inp) inp.value = cfg[k];
    });

    document.querySelectorAll(".preset-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.presetId === state.activePresetId);
    });
  }

  function scheduleRender(delayMs = 360) {
    saveLocalState();
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(() => renderPreview(), delayMs);
  }

  async function renderPreview() {
    if (state.abortCtrl) {
      state.abortCtrl.abort();
    }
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

      el.previewImg.src = data.image_data_url;
      el.pageIndicator.textContent = `第 ${state.pageIndex + 1} / ${state.totalPages} 页`;
      el.btnPrevPage.disabled = state.pageIndex <= 0;
      el.btnNextPage.disabled = state.pageIndex >= state.totalPages - 1;
      el.renderStatus.textContent = `${data.render_ms} ms`;

      // 分题下拉菜单
      if (state.splitH2 && data.docs && data.docs.length > 1) {
        el.docSelect.classList.remove("hidden");
        el.docSelect.innerHTML = data.docs
          .map((d) => `<option value="${d.index}">${d.name}</option>`)
          .join("");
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
    showToast(`正在生成 200 DPI 高清 ${label}，请稍候…`, 6000);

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
    scheduleRender(260);
  }

  async function loadDocumentFile(file) {
    const low = file.name.toLowerCase();
    if (low.endsWith(".docx")) {
      showToast(`正在解析 Word 文档：${file.name}…`, 5000);
      const form = new FormData();
      form.append("file", file);
      try {
        const resp = await fetch("/api/import-doc", { method: "POST", body: form });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || "导入失败");
        el.editor.value = data.markdown || "";
        if (data.filename) el.filename.value = data.filename;
        state.pageIndex = 0;
        state.docIndex = 0;
        updateEditorStats();
        showToast(`已导入 Word 文档：${file.name}`);
        renderPreview();
      } catch (err) {
        showToast(`Word 导入失败：${err.message}`, 4000);
      }
      return;
    }

    const reader = new FileReader();
    reader.onload = () => {
      el.editor.value = String(reader.result || "");
      const stem = file.name.replace(/\.[^.]+$/, "");
      if (stem) el.filename.value = stem;
      state.pageIndex = 0;
      state.docIndex = 0;
      updateEditorStats();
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
      showToast(`已插入手绘插图：${data.filename}`);
    } catch (err) {
      showToast(`插图上传失败：${err.message}`);
    }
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

    // 拖拽导入文件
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
      state.pageIndex = 0;
      state.docIndex = 0;
      updateEditorStats();
      renderPreview();
      showToast("已恢复内置示例文稿");
    });

    $("btn-clear-editor").addEventListener("click", () => {
      el.editor.value = "";
      state.pageIndex = 0;
      updateEditorStats();
      renderPreview();
    });

    $("btn-render-now").addEventListener("click", () => renderPreview());

    el.chkSplitH2.addEventListener("change", () => {
      state.splitH2 = el.chkSplitH2.checked;
      state.docIndex = 0;
      state.pageIndex = 0;
      renderPreview();
    });

    el.docSelect.addEventListener("change", () => {
      state.docIndex = Number(el.docSelect.value);
      state.pageIndex = 0;
      renderPreview();
    });

    el.chkFastPreview.addEventListener("change", () => {
      state.fastPreview = el.chkFastPreview.checked;
      renderPreview();
    });

    el.btnPrevPage.addEventListener("click", () => {
      if (state.pageIndex > 0) {
        state.pageIndex -= 1;
        renderPreview();
      }
    });

    el.btnNextPage.addEventListener("click", () => {
      if (state.pageIndex < state.totalPages - 1) {
        state.pageIndex += 1;
        renderPreview();
      }
    });

    document.querySelectorAll("[data-zoom]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.zoomMode = btn.dataset.zoom === "fit" ? "fit" : Number(btn.dataset.zoom);
        applyZoom();
      });
    });

    el.canvasStage.addEventListener("wheel", (e) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      const base = state.zoomMode === "fit" ? 0.9 : state.zoomMode;
      const next = Math.max(0.45, Math.min(2.0, base + (e.deltaY < 0 ? 0.1 : -0.1)));
      state.zoomMode = Number(next.toFixed(2));
      applyZoom();
    }, { passive: false });

    window.addEventListener("resize", () => {
      if (state.zoomMode === "fit") applyZoom();
    });

    $("btn-reroll-seed").addEventListener("click", () => {
      state.config.seed = Math.floor(Math.random() * 90000) + 1000;
      el.cfgSeed.value = state.config.seed;
      scheduleRender(50);
    });

    // 纸张切换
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
      inp.addEventListener("input", () => {
        state.config[k] = Number(inp.value);
        state.activePresetId = "";
        syncControlsFromConfig();
        scheduleRender(220);
      });
    });

    MARGIN_KEYS.forEach((k) => {
      const inp = $(`cfg-${k}`);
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
      state.config = { ...state.defaultConfig };
      state.activePresetId = "clean_scan";
      syncControlsFromConfig();
      renderPreview();
      showToast("已重置为默认参数");
    });

    $("btn-export-png").addEventListener("click", (e) => triggerExport("/api/export/png", e.currentTarget, "PNG"));
    $("btn-export-pdf").addEventListener("click", (e) => triggerExport("/api/export/pdf", e.currentTarget, "PDF"));
    $("btn-export-zip").addEventListener("click", (e) => triggerExport("/api/export/zip", e.currentTarget, "ZIP"));
  }

  async function init() {
    try {
      const resp = await fetch("/api/meta");
      const meta = await resp.json();
      el.version.textContent = `v${meta.version}`;
      state.defaultConfig = { ...meta.default_config };
      state.sampleMarkdown = meta.sample_markdown || "";
      state.presets = meta.presets || [];

      // 填充字体下拉
      el.cfgFont.innerHTML = (meta.fonts || [])
        .map((f) => `<option value="${f.id}">${f.label}</option>`)
        .join("");

      // 填充预设按钮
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

      // 恢复本地缓存或载入默认示例
      const cachedMd = localStorage.getItem(STORAGE_KEY_MD);
      const cachedCfg = localStorage.getItem(STORAGE_KEY_CFG);
      el.editor.value = cachedMd !== null && cachedMd.trim().length > 0 ? cachedMd : state.sampleMarkdown;
      state.config = cachedCfg ? { ...state.defaultConfig, ...JSON.parse(cachedCfg) } : { ...state.defaultConfig };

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
