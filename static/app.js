(() => {
  const state = {
    settings: {
      download_dir: "",
      last_format: "mp3",
      last_mp3_quality: "320",
      last_mp4_quality: "1080",
      embed_thumbnail: true,
      embed_metadata: true,
    },
    video: null,
    selectedFormat: "mp3",
    selectedQuality: "320",
    tasks: [],
    inspecting: false,
    remote: false, // true when this page is open on a phone over Wi-Fi
    myTaskIds: loadMyTaskIds(), // tasks started from this browser, saved automatically when done
  };

  function loadMyTaskIds() {
    try {
      return new Set(JSON.parse(sessionStorage.getItem("myTaskIds") || "[]"));
    } catch (_) {
      return new Set();
    }
  }

  function rememberMyTask(id) {
    state.myTaskIds.add(id);
    try {
      sessionStorage.setItem("myTaskIds", JSON.stringify([...state.myTaskIds].slice(-50)));
    } catch (_) {}
  }

  // DOM References
  const el = {
    envBadge: document.getElementById("env-badge"),
    downloadDirText: document.getElementById("download-dir-text"),
    btnChooseFolder: document.getElementById("btn-choose-folder"),
    btnOpenFolder: document.getElementById("btn-open-folder"),
    btnUpdateEngine: document.getElementById("btn-update-engine"),

    inspectForm: document.getElementById("inspect-form"),
    urlInput: document.getElementById("url-input"),
    btnClearUrl: document.getElementById("btn-clear-url"),
    btnPaste: document.getElementById("btn-paste"),
    btnInspect: document.getElementById("btn-inspect"),
    inspectError: document.getElementById("inspect-error"),

    previewCard: document.getElementById("preview-card"),
    previewThumb: document.getElementById("preview-thumb"),
    previewDuration: document.getElementById("preview-duration"),
    previewTitle: document.getElementById("preview-title"),
    previewChannel: document.getElementById("preview-channel"),
    previewDateSep: document.getElementById("preview-date-sep"),
    previewDate: document.getElementById("preview-date"),
    playlistNote: document.getElementById("playlist-note"),
    liveNote: document.getElementById("live-note"),

    tabMp3: document.getElementById("tab-mp3"),
    tabMp4: document.getElementById("tab-mp4"),
    qualityLabel: document.getElementById("quality-label"),
    qualityGrid: document.getElementById("quality-grid"),
    mp3Options: document.getElementById("mp3-options"),
    optEmbedThumb: document.getElementById("opt-embed-thumb"),
    optEmbedMeta: document.getElementById("opt-embed-meta"),
    id3Fields: document.getElementById("id3-fields"),
    metaTitle: document.getElementById("meta-title"),
    metaArtist: document.getElementById("meta-artist"),
    metaAlbum: document.getElementById("meta-album"),
    btnDownload: document.getElementById("btn-download"),
    btnDownloadText: document.getElementById("btn-download-text"),

    taskCount: document.getElementById("task-count"),
    btnClearFinished: document.getElementById("btn-clear-finished"),
    emptyState: document.getElementById("empty-state"),
    taskList: document.getElementById("task-list"),
    toastContainer: document.getElementById("toast-container"),

    btnPhone: document.getElementById("btn-phone"),
    phoneModal: document.getElementById("phone-modal"),
    optPhoneEnabled: document.getElementById("opt-phone-enabled"),
    phoneError: document.getElementById("phone-error"),
    phoneBody: document.getElementById("phone-body"),
    phoneQr: document.getElementById("phone-qr"),
    phoneAddress: document.getElementById("phone-address"),
    btnPhoneReset: document.getElementById("btn-phone-reset"),
  };

  function showToast(message, type = "info") {
    const div = document.createElement("div");
    div.className = `toast ${type}`;
    div.textContent = message;
    el.toastContainer.appendChild(div);
    setTimeout(() => {
      div.style.opacity = "0";
      div.style.transform = "translateY(6px)";
      div.style.transition = "opacity 0.2s, transform 0.2s";
      setTimeout(() => div.remove(), 220);
    }, 3000);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `請求失敗 (${res.status})`);
    }
    return data;
  }

  function updateEnvBadge(status) {
    if (!status) return;
    if (status.ffmpeg) {
      el.envBadge.textContent = `引擎就緒 · yt-dlp ${status.ytdlp_version}`;
      el.envBadge.className = "status-pill ready";
    } else {
      el.envBadge.textContent = "缺少 FFmpeg，請檢查 bin 資料夾";
      el.envBadge.className = "status-pill warn";
    }
  }

  function compactPath(fullPath) {
    if (!fullPath) return "downloads";
    const parts = fullPath.split(/[\\/]+/).filter(Boolean);
    if (parts.length <= 2) return fullPath;
    return `…\\${parts.slice(-2).join("\\")}`;
  }

  function applySettings(settings) {
    if (!settings) return;
    state.settings = { ...state.settings, ...settings };
    el.downloadDirText.textContent = compactPath(state.settings.download_dir);
    el.downloadDirText.title = state.settings.download_dir || "";
    el.optEmbedThumb.checked = Boolean(state.settings.embed_thumbnail);
    el.optEmbedMeta.checked = Boolean(state.settings.embed_metadata);
    el.id3Fields.classList.toggle("hidden", !el.optEmbedMeta.checked);
  }

  function setInspectError(msg) {
    if (!msg) {
      el.inspectError.classList.add("hidden");
      el.inspectError.textContent = "";
    } else {
      el.inspectError.textContent = msg;
      el.inspectError.classList.remove("hidden");
    }
  }

  function setInspectLoading(loading) {
    state.inspecting = loading;
    el.btnInspect.disabled = loading;
    el.btnInspect.querySelector(".btn-label").textContent = loading ? "解析中..." : "解析影片";
    el.btnInspect.querySelector(".spinner").classList.toggle("hidden", !loading);
  }

  function isLikelyYouTubeUrl(text) {
    return /^(https?:\/\/)?(www\.|m\.|music\.)?(youtube\.com|youtu\.be)\//i.test((text || "").trim());
  }

  async function inspectUrl(rawUrl) {
    const url = (rawUrl || el.urlInput.value).trim();
    if (!url) {
      setInspectError("請先貼上 YouTube 或 YouTube Music 連結。");
      el.urlInput.focus();
      return;
    }

    setInspectError("");
    setInspectLoading(true);
    try {
      const res = await api("/api/inspect", {
        method: "POST",
        body: JSON.stringify({ url }),
      });
      state.video = res.video;
      state.selectedFormat = state.settings.last_format === "mp4" ? "mp4" : "mp3";
      renderPreview();
    } catch (err) {
      setInspectError(err.message);
    } finally {
      setInspectLoading(false);
    }
  }

  function renderPreview() {
    const v = state.video;
    if (!v) {
      el.previewCard.classList.add("hidden");
      return;
    }

    el.previewThumb.src = v.thumbnail || "";
    el.previewDuration.textContent = v.duration_text || "00:00";
    el.previewTitle.textContent = v.title || "";
    el.previewTitle.title = v.title || "";
    el.previewChannel.textContent = v.channel || "未知頻道";

    if (v.upload_date_text) {
      el.previewDate.textContent = v.upload_date_text;
      el.previewDateSep.classList.remove("hidden");
    } else {
      el.previewDate.textContent = "";
      el.previewDateSep.classList.add("hidden");
    }

    el.playlistNote.classList.toggle("hidden", !v.has_playlist_param);
    el.liveNote.classList.toggle("hidden", !v.is_live);

    el.metaTitle.value = v.suggested_title || v.title || "";
    el.metaArtist.value = v.suggested_artist || v.channel || "";
    el.metaAlbum.value = v.suggested_album || "";

    el.previewCard.classList.remove("hidden");
    selectFormat(state.selectedFormat);
  }

  function selectFormat(fmt) {
    state.selectedFormat = fmt === "mp4" ? "mp4" : "mp3";
    el.tabMp3.classList.toggle("active", state.selectedFormat === "mp3");
    el.tabMp4.classList.toggle("active", state.selectedFormat === "mp4");
    el.mp3Options.classList.toggle("hidden", state.selectedFormat !== "mp3");
    el.qualityLabel.textContent = state.selectedFormat === "mp3" ? "MP3 音質選擇" : "MP4 畫質選擇";
    el.btnDownload.classList.toggle("mp4-mode", state.selectedFormat === "mp4");

    const v = state.video;
    if (!v) return;

    const options = state.selectedFormat === "mp3" ? v.audio_qualities : v.video_qualities;
    const preferred =
      state.selectedFormat === "mp3"
        ? state.settings.last_mp3_quality || "320"
        : state.settings.last_mp4_quality || "1080";

    const match = options.find((o) => o.value === preferred);
    state.selectedQuality = match ? match.value : options[0]?.value || (state.selectedFormat === "mp3" ? "320" : "best");

    renderQualityPills(options);
    updateDownloadButtonLabel();
  }

  function renderQualityPills(options) {
    el.qualityGrid.innerHTML = "";
    for (const opt of options) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `quality-pill ${state.selectedFormat}${opt.value === state.selectedQuality ? " active" : ""}`;
      btn.innerHTML = `
        <span class="q-title">${escapeHtml(opt.label)}</span>
        <span class="q-desc">${escapeHtml(opt.desc)}</span>
      `;
      btn.addEventListener("click", () => {
        state.selectedQuality = opt.value;
        el.qualityGrid.querySelectorAll(".quality-pill").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        updateDownloadButtonLabel();
      });
      el.qualityGrid.appendChild(btn);
    }
  }

  function updateDownloadButtonLabel() {
    if (state.selectedFormat === "mp3") {
      el.btnDownloadText.textContent = `開始下載 MP3 (${state.selectedQuality} kbps)`;
    } else {
      const qLabel = state.selectedQuality === "best" ? "最高畫質" : `${state.selectedQuality}p`;
      el.btnDownloadText.textContent = `開始下載 MP4 (${qLabel})`;
    }
  }

  async function startDownloadFromPreview() {
    const v = state.video;
    if (!v) return;

    el.btnDownload.disabled = true;
    try {
      const payload = {
        url: v.url,
        format: state.selectedFormat,
        quality: state.selectedQuality,
        title: v.title,
        channel: v.channel,
        thumbnail: v.thumbnail,
        duration_text: v.duration_text,
        upload_date: v.upload_date,
        embed_thumbnail: el.optEmbedThumb.checked,
        embed_metadata: el.optEmbedMeta.checked,
        meta_title: el.metaTitle.value.trim() || v.title,
        meta_artist: el.metaArtist.value.trim() || v.channel,
        meta_album: el.metaAlbum.value.trim(),
      };

      const res = await api("/api/download", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      // Remember preferred settings locally too
      state.settings.last_format = payload.format;
      if (payload.format === "mp3") state.settings.last_mp3_quality = payload.quality;
      else state.settings.last_mp4_quality = payload.quality;
      state.settings.embed_thumbnail = payload.embed_thumbnail;
      state.settings.embed_metadata = payload.embed_metadata;

      rememberMyTask(res.task.id);
      upsertTask(res.task);
      showToast(
        state.remote ? `已加入下載，完成後會自動存到手機：${payload.meta_title}` : `已加入下載：${payload.meta_title}`,
        "success"
      );
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      el.btnDownload.disabled = false;
    }
  }

  async function retryTask(task) {
    try {
      const payload = {
        url: task.url,
        format: task.format,
        quality: task.quality,
        title: task.title,
        channel: task.channel,
        thumbnail: task.thumbnail,
        duration_text: task.duration_text,
        upload_date: task.upload_date,
        embed_thumbnail: task.embed_thumbnail,
        embed_metadata: task.embed_metadata,
        meta_title: task.meta_title,
        meta_artist: task.meta_artist,
        meta_album: task.meta_album,
      };
      const res = await api("/api/download", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      rememberMyTask(res.task.id);
      upsertTask(res.task);
      showToast("已重新開始下載", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function upsertTask(task) {
    if (!task || !task.id) return;
    const idx = state.tasks.findIndex((t) => t.id === task.id);
    if (idx >= 0) {
      state.tasks[idx] = task;
    } else {
      state.tasks.unshift(task);
    }
    renderTasks();
  }

  function removeTaskLocal(taskId) {
    state.tasks = state.tasks.filter((t) => t.id !== taskId);
    renderTasks();
  }

  function renderTasks() {
    el.taskCount.textContent = String(state.tasks.length);
    el.emptyState.classList.toggle("hidden", state.tasks.length > 0);

    const hasFinished = state.tasks.some((t) =>
      ["completed", "cancelled", "error"].includes(t.status)
    );
    el.btnClearFinished.classList.toggle("hidden", !hasFinished);

    el.taskList.innerHTML = "";
    for (const task of state.tasks) {
      const item = document.createElement("div");
      item.className = "task-item";
      item.dataset.id = task.id;

      const isActive = ["queued", "downloading", "converting", "tagging"].includes(task.status);
      const isIndeterminate = ["queued", "converting", "tagging"].includes(task.status);

      let fillClass = task.format === "mp4" ? "mp4" : "mp3";
      if (isIndeterminate) fillClass += " indeterminate";
      else if (task.status === "completed") fillClass = "completed";
      else if (task.status === "error") fillClass = "error";
      else if (task.status === "cancelled") fillClass = "cancelled";

      const widthPct =
        task.status === "completed" ? 100 : Math.max(0, Math.min(100, Number(task.progress || 0)));

      let metaHtml = "";
      if (task.status === "downloading") {
        const parts = [
          `<span class="task-status-active">${escapeHtml(task.status_text)}</span>`,
          `<span>${widthPct.toFixed(1)}%</span>`,
        ];
        if (task.speed_text) parts.push(`<span>${escapeHtml(task.speed_text)}</span>`);
        if (task.size_text) parts.push(`<span>${escapeHtml(task.size_text)}</span>`);
        if (task.eta_text) parts.push(`<span>剩餘 ${escapeHtml(task.eta_text)}</span>`);
        metaHtml = parts.join(`<span class="dot">·</span>`);
      } else if (task.status === "completed") {
        const parts = [`<span class="task-status-ok">✓ 已完成</span>`];
        if (task.file_size_text) parts.push(`<span>${escapeHtml(task.file_size_text)}</span>`);
        if (task.file_name) parts.push(`<span title="${escapeHtml(task.file_path)}">${escapeHtml(task.file_name)}</span>`);
        metaHtml = parts.join(`<span class="dot">·</span>`);
      } else if (task.status === "error") {
        metaHtml = `<span class="task-status-err">✕ ${escapeHtml(task.error || "下載失敗")}</span>`;
      } else if (task.status === "cancelled") {
        metaHtml = `<span>已取消下載</span>`;
      } else {
        metaHtml = `<span class="task-status-active">${escapeHtml(task.status_text || "處理中...")}</span>`;
      }

      let actionsHtml = "";
      if (isActive) {
        actionsHtml = `<button class="btn-action danger" data-action="cancel">取消</button>`;
      } else if (task.status === "completed" && state.remote) {
        const saveBtn =
          task.file_exists === false
            ? `<span class="task-status-err">電腦上的檔案已不存在</span>`
            : `<a class="btn-action primary" href="${escapeHtml(fileUrl(task))}" download>存到手機</a>`;
        actionsHtml = `
          ${saveBtn}
          <button class="btn-action icon-only" data-action="remove" title="移除記錄" aria-label="移除記錄">✕</button>
        `;
      } else if (task.status === "completed") {
        actionsHtml = `
          <button class="btn-action primary" data-action="play" title="以預設播放器開啟">播放</button>
          <button class="btn-action" data-action="reveal" title="在檔案總管中顯示">開啟位置</button>
          <button class="btn-action icon-only" data-action="remove" title="移除記錄">✕</button>
        `;
      } else {
        actionsHtml = `
          <button class="btn-action" data-action="retry">重試</button>
          <button class="btn-action icon-only" data-action="remove" title="移除記錄">✕</button>
        `;
      }

      const thumbSrc = task.thumbnail || "";
      const displayTitle = task.format === "mp3" && task.meta_title ? task.meta_title : task.title;

      item.innerHTML = `
        <div class="task-thumb">
          ${thumbSrc ? `<img src="${escapeHtml(thumbSrc)}" alt="" loading="lazy" />` : ""}
          <span class="task-fmt-tag ${escapeHtml(task.format)}">${escapeHtml(task.format)}</span>
        </div>
        <div class="task-body">
          <div class="task-top">
            <span class="task-title" title="${escapeHtml(displayTitle)}">${escapeHtml(displayTitle)}</span>
            <span class="task-quality">${escapeHtml(task.quality_badge || task.quality)}</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill ${fillClass}" style="width: ${widthPct}%"></div>
          </div>
          <div class="task-meta">${metaHtml}</div>
        </div>
        <div class="task-actions">${actionsHtml}</div>
      `;

      item.querySelectorAll("button[data-action]").forEach((btn) => {
        btn.addEventListener("click", () => handleTaskAction(btn.dataset.action, task));
      });

      el.taskList.appendChild(item);
    }
  }

  async function handleTaskAction(action, task) {
    try {
      if (action === "cancel") {
        await api(`/api/tasks/${encodeURIComponent(task.id)}/cancel`, { method: "POST" });
      } else if (action === "remove") {
        await api(`/api/tasks/${encodeURIComponent(task.id)}`, { method: "DELETE" });
        removeTaskLocal(task.id);
      } else if (action === "retry") {
        await retryTask(task);
      } else if (action === "reveal") {
        await api("/api/open-file", {
          method: "POST",
          body: JSON.stringify({ path: task.file_path, reveal: true }),
        });
      } else if (action === "play") {
        await api("/api/open-file", {
          method: "POST",
          body: JSON.stringify({ path: task.file_path, reveal: false }),
        });
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function fileUrl(task) {
    return `/api/tasks/${encodeURIComponent(task.id)}/file`;
  }

  // On a phone, save a finished download automatically, like a download website would.
  function saveToPhone(task) {
    const a = document.createElement("a");
    a.href = fileUrl(task);
    a.download = task.file_name || "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function handleTaskUpdate(task) {
    const prev = state.tasks.find((t) => t.id === task.id);
    upsertTask(task);
    if (
      state.remote &&
      task.status === "completed" &&
      prev &&
      prev.status !== "completed" &&
      state.myTaskIds.has(task.id)
    ) {
      showToast(`下載完成，正在存到手機：${task.file_name || task.title}`, "success");
      saveToPhone(task);
    }
  }

  function connectEvents() {
    const es = new EventSource("/api/events");

    es.addEventListener("init", (e) => {
      try {
        state.tasks = JSON.parse(e.data);
        renderTasks();
      } catch (_) {}
    });

    es.addEventListener("task_update", (e) => {
      try {
        handleTaskUpdate(JSON.parse(e.data));
      } catch (_) {}
    });

    es.addEventListener("task_removed", (e) => {
      try {
        const { id } = JSON.parse(e.data);
        removeTaskLocal(id);
      } catch (_) {}
    });

    es.addEventListener("tasks_sync", (e) => {
      try {
        state.tasks = JSON.parse(e.data);
        renderTasks();
      } catch (_) {}
    });
  }

  // Event Bindings
  el.inspectForm.addEventListener("submit", (e) => {
    e.preventDefault();
    inspectUrl();
  });

  el.urlInput.addEventListener("input", () => {
    el.btnClearUrl.classList.toggle("hidden", !el.urlInput.value);
    if (el.inspectError.textContent) setInspectError("");
  });

  el.urlInput.addEventListener("paste", () => {
    setTimeout(() => {
      el.btnClearUrl.classList.toggle("hidden", !el.urlInput.value);
      if (isLikelyYouTubeUrl(el.urlInput.value) && !state.inspecting) {
        inspectUrl(el.urlInput.value);
      }
    }, 30);
  });

  el.btnClearUrl.addEventListener("click", () => {
    el.urlInput.value = "";
    el.btnClearUrl.classList.add("hidden");
    setInspectError("");
    el.urlInput.focus();
  });

  el.btnPaste.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (!text || !text.trim()) {
        showToast("剪貼簿內沒有文字內容", "error");
        return;
      }
      el.urlInput.value = text.trim();
      el.btnClearUrl.classList.remove("hidden");
      inspectUrl(text.trim());
    } catch (_) {
      el.urlInput.focus();
      showToast(state.remote ? "請長按輸入框，選擇「貼上」" : "請在輸入框中按 Ctrl+V 貼上連結", "info");
    }
  });

  // ---- Phone pairing dialog (desktop) ----
  function renderPhoneInfo(phone) {
    el.optPhoneEnabled.checked = Boolean(phone.enabled);
    const err = phone.error || (phone.enabled && !phone.running ? "手機連線無法啟動。" : "");
    el.phoneError.textContent = err;
    el.phoneError.classList.toggle("hidden", !err);
    const ready = Boolean(phone.running && phone.url);
    el.phoneBody.classList.toggle("hidden", !ready);
    // qr_svg is generated by our own server (segno), not from user input.
    el.phoneQr.innerHTML = ready && phone.qr_svg ? phone.qr_svg : "";
    el.phoneQr.classList.toggle("hidden", !phone.qr_svg);
    el.phoneAddress.textContent = phone.address || "";
  }

  async function openPhoneModal() {
    el.phoneModal.classList.remove("hidden");
    try {
      const res = await api("/api/phone");
      renderPhoneInfo(res.phone);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function closePhoneModal() {
    el.phoneModal.classList.add("hidden");
  }

  async function updatePhone(patch) {
    el.optPhoneEnabled.disabled = true;
    try {
      const res = await api("/api/phone", { method: "POST", body: JSON.stringify(patch) });
      renderPhoneInfo(res.phone);
      return res.phone;
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      el.optPhoneEnabled.disabled = false;
    }
  }

  el.btnPhone.addEventListener("click", openPhoneModal);
  el.phoneModal.querySelectorAll("[data-close]").forEach((n) => n.addEventListener("click", closePhoneModal));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el.phoneModal.classList.contains("hidden")) closePhoneModal();
  });
  el.optPhoneEnabled.addEventListener("change", () => updatePhone({ enabled: el.optPhoneEnabled.checked }));
  el.btnPhoneReset.addEventListener("click", async () => {
    const phone = await updatePhone({ reset_token: true });
    if (phone) showToast("已重設配對，請用手機重新掃描 QR code", "success");
  });

  el.tabMp3.addEventListener("click", () => selectFormat("mp3"));
  el.tabMp4.addEventListener("click", () => selectFormat("mp4"));

  el.optEmbedMeta.addEventListener("change", () => {
    el.id3Fields.classList.toggle("hidden", !el.optEmbedMeta.checked);
  });

  el.btnDownload.addEventListener("click", startDownloadFromPreview);

  el.btnChooseFolder.addEventListener("click", async () => {
    try {
      const res = await api("/api/choose-folder", { method: "POST" });
      if (res.changed && res.settings) {
        applySettings(res.settings);
        showToast("已更新儲存資料夾", "success");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  el.btnOpenFolder.addEventListener("click", async () => {
    try {
      await api("/api/open-folder", { method: "POST" });
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  el.btnUpdateEngine.addEventListener("click", async () => {
    if (el.btnUpdateEngine.classList.contains("spinning")) return;
    el.btnUpdateEngine.classList.add("spinning");
    showToast("正在檢查更新 yt-dlp 下載引擎...", "info");
    try {
      const res = await api("/api/update-ytdlp", { method: "POST" });
      showToast(res.message || "更新完成", "success");
    } catch (err) {
      showToast(`更新失敗：${err.message}`, "error");
    } finally {
      el.btnUpdateEngine.classList.remove("spinning");
    }
  });

  el.btnClearFinished.addEventListener("click", async () => {
    try {
      await api("/api/tasks/clear", { method: "POST" });
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  window.addEventListener("beforeunload", (e) => {
    const hasActive = state.tasks.some((t) =>
      ["queued", "downloading", "converting", "tagging"].includes(t.status)
    );
    if (hasActive) {
      e.preventDefault();
      e.returnValue = "";
    }
  });

  // Initialize
  async function init() {
    try {
      const data = await api("/api/state");
      state.remote = Boolean(data.client && data.client.remote);
      document.body.classList.toggle("remote", state.remote);
      applySettings(data.settings);
      updateEnvBadge(data.status);
      state.tasks = data.tasks || [];
      renderTasks();
    } catch (err) {
      showToast(`無法連線至本機伺服器：${err.message}`, "error");
    }
    connectEvents();
  }

  init();
})();
