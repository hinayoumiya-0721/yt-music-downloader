(() => {
  const state = {
    settings: {
      download_dir: "",
      last_format: "mp3",
      last_mp3_quality: "320",
      last_mp4_quality: "1080",
      embed_thumbnail: true,
      embed_metadata: true,
      playlist_subfolder: true,
      playlist_skip_existing: true,
    },
    video: null,
    playlist: null,
    selectedFormat: "mp3",
    selectedQuality: "320",
    playlistFormat: "mp3",
    playlistQuality: "320",
    selectedPlaylistKeys: new Set(),
    playlistFilter: "",
    playlistAutoHint: "",
    visibleFinishedLimit: 80,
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
    btnLoadPlaylist: document.getElementById("btn-load-playlist"),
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

    playlistCard: document.getElementById("playlist-card"),
    plThumb: document.getElementById("pl-thumb"),
    plCountPill: document.getElementById("pl-count-pill"),
    plTitle: document.getElementById("pl-title"),
    plChannel: document.getElementById("pl-channel"),
    plDurSep: document.getElementById("pl-dur-sep"),
    plTotalDur: document.getElementById("pl-total-dur"),
    plNote: document.getElementById("pl-note"),
    btnSwitchSingle: document.getElementById("btn-switch-single"),
    plTabMp3: document.getElementById("pl-tab-mp3"),
    plTabMp4: document.getElementById("pl-tab-mp4"),
    plQualityLabel: document.getElementById("pl-quality-label"),
    plQualityGrid: document.getElementById("pl-quality-grid"),
    plOptionsBar: document.getElementById("pl-options-bar"),
    plOptSubfolder: document.getElementById("pl-opt-subfolder"),
    plOptSkipExisting: document.getElementById("pl-opt-skip-existing"),
    plWrapThumb: document.getElementById("pl-wrap-thumb"),
    plWrapMeta: document.getElementById("pl-wrap-meta"),
    plOptEmbedThumb: document.getElementById("pl-opt-embed-thumb"),
    plOptEmbedMeta: document.getElementById("pl-opt-embed-meta"),
    plSelectedCount: document.getElementById("pl-selected-count"),
    plSearch: document.getElementById("pl-search"),
    btnPlSelectMissing: document.getElementById("btn-pl-select-missing"),
    btnPlSelectAll: document.getElementById("btn-pl-select-all"),
    btnPlSelectNone: document.getElementById("btn-pl-select-none"),
    plItemList: document.getElementById("pl-item-list"),
    btnDownloadPlaylist: document.getElementById("btn-download-playlist"),
    btnDownloadPlaylistText: document.getElementById("btn-download-playlist-text"),

    taskCount: document.getElementById("task-count"),
    taskActiveBadge: document.getElementById("task-active-badge"),
    btnCancelAll: document.getElementById("btn-cancel-all"),
    btnClearFinished: document.getElementById("btn-clear-finished"),
    emptyState: document.getElementById("empty-state"),
    taskList: document.getElementById("task-list"),
    btnShowMoreTasks: document.getElementById("btn-show-more-tasks"),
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
    el.plOptEmbedThumb.checked = Boolean(state.settings.embed_thumbnail);
    el.plOptEmbedMeta.checked = Boolean(state.settings.embed_metadata);
    el.plOptSubfolder.checked = state.settings.playlist_subfolder !== false;
    el.plOptSkipExisting.checked = state.settings.playlist_skip_existing !== false;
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

  async function inspectUrl(rawUrl, mode = "auto") {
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
        body: JSON.stringify({ url, mode }),
      });
      if (res.kind === "playlist" && res.playlist) {
        state.video = null;
        state.playlist = res.playlist;
        state.playlistFormat = state.settings.last_format === "mp4" ? "mp4" : "mp3";
        state.playlistFilter = "";
        state.playlistAutoHint = "";
        el.plSearch.value = "";
        el.plOptSubfolder.checked = state.settings.playlist_subfolder !== false;
        el.plOptSkipExisting.checked = state.settings.playlist_skip_existing !== false;

        const items = res.playlist.items || [];
        const missingItems = items.filter((item) => !isPlaylistItemDownloaded(item));
        const doneCount = items.length - missingItems.length;
        if (doneCount > 0 && missingItems.length > 0 && el.plOptSkipExisting.checked) {
          state.selectedPlaylistKeys = new Set(missingItems.map((item) => playlistItemKey(item)));
          state.playlistAutoHint = `已偵測到 ${doneCount} 首已下載，已自動勾選尚未下載的 ${missingItems.length} 首`;
        } else {
          state.selectedPlaylistKeys = new Set(items.map((item) => playlistItemKey(item)));
        }

        el.previewCard.classList.add("hidden");
        renderPlaylistPreview();
      } else {
        state.playlist = null;
        state.video = res.video;
        state.selectedFormat = state.settings.last_format === "mp4" ? "mp4" : "mp3";
        el.playlistCard.classList.add("hidden");
        renderPreview();
      }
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

  // ---- Playlist Preview & Batch Download ----
  function playlistItemKey(item) {
    return `${item.index}:${item.id || item.url}`;
  }

  function currentExistingKey() {
    const scope = !state.remote && el.plOptSubfolder.checked ? "sub" : "root";
    return `${state.playlistFormat}_${scope}`;
  }

  function isPlaylistItemDownloaded(item) {
    if (!item || !item.existing) return false;
    return Boolean(item.existing[currentExistingKey()]);
  }

  function getFilteredPlaylistItems() {
    const pl = state.playlist;
    if (!pl) return [];
    const q = state.playlistFilter.trim().toLowerCase();
    if (!q) return pl.items;
    return pl.items.filter(
      (item) =>
        (item.title || "").toLowerCase().includes(q) ||
        (item.channel || "").toLowerCase().includes(q)
    );
  }

  function renderPlaylistNotes() {
    const pl = state.playlist;
    if (!pl) return;
    const notes = [];
    if (state.playlistAutoHint) {
      notes.push(state.playlistAutoHint);
    }
    if (pl.skipped_count > 0) {
      notes.push(`已自動略過 ${pl.skipped_count} 首私人或已移除影片`);
    }
    if (pl.truncated) {
      notes.push(
        pl.is_mix
          ? `自動合輯（Mix）最多載入前 ${pl.max_items} 首以避免無限循環`
          : `清單項目較多，已載入前 ${pl.max_items} 首`
      );
    } else if (pl.is_mix) {
      notes.push("此為 YouTube 自動合輯（Mix），清單內容可能隨時間變動");
    }
    if (notes.length > 0) {
      el.plNote.textContent = notes.join(" · ");
      el.plNote.classList.remove("hidden");
    } else {
      el.plNote.textContent = "";
      el.plNote.classList.add("hidden");
    }
  }

  function renderPlaylistPreview() {
    const pl = state.playlist;
    if (!pl) {
      el.playlistCard.classList.add("hidden");
      return;
    }

    el.plThumb.src = pl.thumbnail || "";
    el.plCountPill.textContent = `${pl.count} 首`;
    el.plTitle.textContent = pl.title || "YouTube 播放清單";
    el.plTitle.title = pl.title || "";
    el.plChannel.textContent = pl.channel || "YouTube 播放清單";

    if (pl.total_duration_text) {
      el.plTotalDur.textContent = `總時長 ${pl.total_duration_text}`;
      el.plDurSep.classList.remove("hidden");
    } else {
      el.plTotalDur.textContent = "";
      el.plDurSep.classList.add("hidden");
    }

    el.btnSwitchSingle.classList.toggle("hidden", !pl.has_video_param);
    renderPlaylistNotes();

    el.plOptEmbedThumb.checked = Boolean(state.settings.embed_thumbnail);
    el.plOptEmbedMeta.checked = Boolean(state.settings.embed_metadata);
    el.plOptSubfolder.checked = state.settings.playlist_subfolder !== false;
    el.plOptSkipExisting.checked = state.settings.playlist_skip_existing !== false;

    el.playlistCard.classList.remove("hidden");
    selectPlaylistFormat(state.playlistFormat);
  }

  function selectPlaylistFormat(fmt) {
    state.playlistFormat = fmt === "mp4" ? "mp4" : "mp3";
    el.plTabMp3.classList.toggle("active", state.playlistFormat === "mp3");
    el.plTabMp4.classList.toggle("active", state.playlistFormat === "mp4");
    el.plWrapThumb.classList.toggle("hidden", state.playlistFormat !== "mp3");
    el.plWrapMeta.classList.toggle("hidden", state.playlistFormat !== "mp3");
    el.plQualityLabel.textContent = state.playlistFormat === "mp3" ? "MP3 音質選擇" : "MP4 畫質選擇";
    el.btnDownloadPlaylist.classList.toggle("mp4-mode", state.playlistFormat === "mp4");

    const pl = state.playlist;
    if (!pl) return;

    const options = state.playlistFormat === "mp3" ? pl.audio_qualities : pl.video_qualities;
    const preferred =
      state.playlistFormat === "mp3"
        ? state.settings.last_mp3_quality || "320"
        : state.settings.last_mp4_quality || "1080";

    const match = options.find((o) => o.value === preferred);
    state.playlistQuality =
      match ? match.value : options[0]?.value || (state.playlistFormat === "mp3" ? "320" : "best");

    renderPlaylistQualityPills(options);
    renderPlaylistItems();
    updatePlaylistSelectionSummary();
  }

  function renderPlaylistQualityPills(options) {
    el.plQualityGrid.innerHTML = "";
    for (const opt of options) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `quality-pill ${state.playlistFormat}${opt.value === state.playlistQuality ? " active" : ""}`;
      btn.innerHTML = `
        <span class="q-title">${escapeHtml(opt.label)}</span>
        <span class="q-desc">${escapeHtml(opt.desc)}</span>
      `;
      btn.addEventListener("click", () => {
        state.playlistQuality = opt.value;
        el.plQualityGrid.querySelectorAll(".quality-pill").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        updatePlaylistSelectionSummary();
      });
      el.plQualityGrid.appendChild(btn);
    }
  }

  function renderPlaylistItems() {
    const items = getFilteredPlaylistItems();
    const isMp4 = state.playlistFormat === "mp4";
    el.plItemList.innerHTML = "";

    if (items.length === 0) {
      el.plItemList.innerHTML = `<div class="pl-empty-filter">找不到符合「${escapeHtml(state.playlistFilter)}」的曲目</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const item of items) {
      const key = playlistItemKey(item);
      const checked = state.selectedPlaylistKeys.has(key);
      const downloaded = isPlaylistItemDownloaded(item);
      const row = document.createElement("label");
      row.className = `pl-row${checked ? " checked" : ""}${downloaded ? " downloaded" : ""}${isMp4 ? " mp4-theme" : ""}`;
      row.innerHTML = `
        <input type="checkbox" class="pl-check" ${checked ? "checked" : ""} />
        <span class="pl-idx">${String(item.index).padStart(2, "0")}</span>
        <span class="pl-thumb">
          ${item.thumbnail ? `<img src="${escapeHtml(item.thumbnail)}" alt="" loading="lazy" />` : ""}
        </span>
        <span class="pl-info">
          <span class="pl-item-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span>
          <span class="pl-item-channel">${escapeHtml(item.channel || "")}</span>
        </span>
        <span class="pl-row-right">
          ${downloaded ? `<span class="pl-done-tag">已下載</span>` : ""}
          <span class="pl-item-dur">${escapeHtml(item.duration_text || "")}</span>
        </span>
      `;
      const cb = row.querySelector(".pl-check");
      cb.addEventListener("change", () => {
        if (cb.checked) {
          state.selectedPlaylistKeys.add(key);
          row.classList.add("checked");
        } else {
          state.selectedPlaylistKeys.delete(key);
          row.classList.remove("checked");
        }
        updatePlaylistSelectionSummary();
      });
      frag.appendChild(row);
    }
    el.plItemList.appendChild(frag);
  }

  function updatePlaylistSelectionSummary() {
    const pl = state.playlist;
    if (!pl) return;
    const total = pl.items.length;
    const downloadedTotal = pl.items.filter((item) => isPlaylistItemDownloaded(item)).length;
    const selected = state.selectedPlaylistKeys.size;
    el.plSelectedCount.textContent =
      downloadedTotal > 0
        ? `已選 ${selected} / ${total} 首（${downloadedTotal} 首已下載）`
        : `已選 ${selected} / ${total} 首`;

    el.btnPlSelectMissing.classList.toggle("hidden", downloadedTotal === 0 || downloadedTotal === total);

    el.btnDownloadPlaylist.disabled = selected === 0;
    if (selected === 0) {
      el.btnDownloadPlaylistText.textContent = "請至少勾選一首曲目";
      return;
    }
    if (state.playlistFormat === "mp3") {
      el.btnDownloadPlaylistText.textContent = `開始下載已選取的 ${selected} 首 MP3 (${state.playlistQuality} kbps)`;
    } else {
      const qLabel = state.playlistQuality === "best" ? "最高畫質" : `${state.playlistQuality}p`;
      el.btnDownloadPlaylistText.textContent = `開始下載已選取的 ${selected} 支 MP4 (${qLabel})`;
    }
  }

  async function startBatchDownload() {
    const pl = state.playlist;
    if (!pl) return;
    const selectedItems = pl.items.filter((item) =>
      state.selectedPlaylistKeys.has(playlistItemKey(item))
    );
    if (selectedItems.length === 0) {
      showToast("請至少勾選一首曲目", "error");
      return;
    }

    el.btnDownloadPlaylist.disabled = true;
    try {
      const payload = {
        items: selectedItems,
        format: state.playlistFormat,
        quality: state.playlistQuality,
        embed_thumbnail: el.plOptEmbedThumb.checked,
        embed_metadata: el.plOptEmbedMeta.checked,
        playlist_title: pl.title,
        create_subfolder: state.remote ? false : el.plOptSubfolder.checked,
        skip_existing: el.plOptSkipExisting.checked,
      };

      const res = await api("/api/download-batch", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      state.settings.last_format = payload.format;
      if (payload.format === "mp3") state.settings.last_mp3_quality = payload.quality;
      else state.settings.last_mp4_quality = payload.quality;
      state.settings.embed_thumbnail = payload.embed_thumbnail;
      state.settings.embed_metadata = payload.embed_metadata;
      if (!state.remote) {
        state.settings.playlist_subfolder = payload.create_subfolder;
        state.settings.playlist_skip_existing = payload.skip_existing;
      }

      const created = res.tasks || [];
      const skipped = Number(res.skipped_existing || 0);
      if (state.remote && created.length === 1) {
        rememberMyTask(created[0].id);
      }

      if (created.length === 0 && skipped > 0) {
        showToast(`所選的 ${skipped} 首皆已下載完成，無需重複下載`, "info");
      } else if (state.remote && created.length > 1) {
        const skipNote = skipped > 0 ? `已跳過 ${skipped} 首已下載，` : "";
        showToast(`${skipNote}已加入 ${created.length} 首下載，完成後可逐一點擊「存到手機」`, "success");
      } else {
        const skipNote = skipped > 0 ? `已跳過 ${skipped} 首已下載，` : "";
        const subHint = !state.remote && payload.create_subfolder ? `（儲存至「${pl.title}」子資料夾）` : "";
        showToast(`${skipNote}已加入 ${created.length} 個下載任務${subHint}`, "success");
      }
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      updatePlaylistSelectionSummary();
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
        auto_tags: Boolean(task.auto_tags),
        fallback_album: task.fallback_album || "",
        playlist_title: task.playlist_title || "",
      };
      if (!state.remote && task.output_dir) {
        payload.output_dir = task.output_dir;
      }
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

  function isTaskActive(task) {
    return ["queued", "downloading", "converting", "tagging"].includes(task.status);
  }

  function updateTaskHeaderBadges() {
    el.taskCount.textContent = String(state.tasks.length);
    el.emptyState.classList.toggle("hidden", state.tasks.length > 0);

    const activeCount = state.tasks.filter(isTaskActive).length;
    el.taskActiveBadge.textContent = `進行中 ${activeCount}`;
    el.taskActiveBadge.classList.toggle("hidden", activeCount === 0);
    el.btnCancelAll.classList.toggle("hidden", activeCount === 0);

    const hasFinished = state.tasks.some((t) =>
      ["completed", "cancelled", "error"].includes(t.status)
    );
    el.btnClearFinished.classList.toggle("hidden", !hasFinished);
  }

  function buildTaskElement(task) {
    const item = document.createElement("div");
    item.className = "task-item";
    item.dataset.id = task.id;

    const isActive = isTaskActive(task);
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
      const doneLabel = task.status_text && task.status_text !== "下載完成" ? task.status_text : "已完成";
      const parts = [`<span class="task-status-ok">✓ ${escapeHtml(doneLabel)}</span>`];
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
    const playlistTag = task.playlist_title
      ? `<span class="task-playlist-tag" title="${escapeHtml(task.playlist_title)}">${escapeHtml(task.playlist_title)}</span>`
      : "";

    item.innerHTML = `
      <div class="task-thumb">
        ${thumbSrc ? `<img src="${escapeHtml(thumbSrc)}" alt="" loading="lazy" />` : ""}
        <span class="task-fmt-tag ${escapeHtml(task.format)}">${escapeHtml(task.format)}</span>
      </div>
      <div class="task-body">
        <div class="task-top">
          <span class="task-title" title="${escapeHtml(displayTitle)}">${escapeHtml(displayTitle)}</span>
          <span class="task-quality">${escapeHtml(task.quality_badge || task.quality)}</span>
          ${playlistTag}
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
    return item;
  }

  function upsertTask(task) {
    if (!task || !task.id) return;
    const idx = state.tasks.findIndex((t) => t.id === task.id);
    if (idx >= 0) {
      const prevActive = isTaskActive(state.tasks[idx]);
      const nowActive = isTaskActive(task);
      state.tasks[idx] = task;

      // Fast O(1) in-place DOM update during rapid progress ticks
      const mounted = el.taskList.querySelector(`.task-item[data-id="${CSS.escape(task.id)}"]`);
      if (mounted && prevActive === nowActive) {
        mounted.replaceWith(buildTaskElement(task));
        updateTaskHeaderBadges();
        return;
      }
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
    updateTaskHeaderBadges();

    el.taskList.innerHTML = "";
    const frag = document.createDocumentFragment();
    let finishedShown = 0;
    let hiddenFinished = 0;

    for (const task of state.tasks) {
      if (isTaskActive(task)) {
        frag.appendChild(buildTaskElement(task));
      } else if (finishedShown < state.visibleFinishedLimit) {
        frag.appendChild(buildTaskElement(task));
        finishedShown += 1;
      } else {
        hiddenFinished += 1;
      }
    }

    el.taskList.appendChild(frag);
    if (hiddenFinished > 0) {
      el.btnShowMoreTasks.textContent = `顯示更多記錄（還有 ${hiddenFinished} 筆）`;
      el.btnShowMoreTasks.classList.remove("hidden");
    } else {
      el.btnShowMoreTasks.classList.add("hidden");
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

  function markPlaylistItemDownloaded(task) {
    if (!state.playlist || !task || task.status !== "completed") return;
    let changed = false;
    const norm = (p) => String(p || "").replace(/[\\/]+$/, "").toLowerCase();
    const isSub = Boolean(task.output_dir && norm(task.output_dir) !== norm(state.settings.download_dir));
    const key = `${task.format}_${isSub ? "sub" : "root"}`;
    for (const item of state.playlist.items || []) {
      if (item.url === task.url) {
        if (!item.existing) item.existing = {};
        if (!item.existing[key]) {
          item.existing[key] = true;
          changed = true;
        }
      }
    }
    if (changed) {
      renderPlaylistItems();
      updatePlaylistSelectionSummary();
    }
  }

  function handleTaskUpdate(task) {
    const prev = state.tasks.find((t) => t.id === task.id);
    upsertTask(task);
    if (task.status === "completed" && (!prev || prev.status !== "completed")) {
      markPlaylistItemDownloaded(task);
    }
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

  el.btnLoadPlaylist.addEventListener("click", () => {
    const url = (state.video && state.video.original_url) || el.urlInput.value;
    inspectUrl(url, "playlist");
  });

  el.btnSwitchSingle.addEventListener("click", () => {
    const url = (state.playlist && state.playlist.url) || el.urlInput.value;
    inspectUrl(url, "single");
  });

  el.plTabMp3.addEventListener("click", () => selectPlaylistFormat("mp3"));
  el.plTabMp4.addEventListener("click", () => selectPlaylistFormat("mp4"));

  el.plOptSubfolder.addEventListener("change", () => {
    renderPlaylistItems();
    updatePlaylistSelectionSummary();
  });

  el.plSearch.addEventListener("input", () => {
    state.playlistFilter = el.plSearch.value;
    renderPlaylistItems();
  });

  el.btnPlSelectMissing.addEventListener("click", () => {
    for (const item of getFilteredPlaylistItems()) {
      const key = playlistItemKey(item);
      if (isPlaylistItemDownloaded(item)) {
        state.selectedPlaylistKeys.delete(key);
      } else {
        state.selectedPlaylistKeys.add(key);
      }
    }
    renderPlaylistItems();
    updatePlaylistSelectionSummary();
  });

  el.btnPlSelectAll.addEventListener("click", () => {
    for (const item of getFilteredPlaylistItems()) {
      state.selectedPlaylistKeys.add(playlistItemKey(item));
    }
    renderPlaylistItems();
    updatePlaylistSelectionSummary();
  });

  el.btnPlSelectNone.addEventListener("click", () => {
    for (const item of getFilteredPlaylistItems()) {
      state.selectedPlaylistKeys.delete(playlistItemKey(item));
    }
    renderPlaylistItems();
    updatePlaylistSelectionSummary();
  });

  el.btnDownloadPlaylist.addEventListener("click", startBatchDownload);

  el.btnShowMoreTasks.addEventListener("click", () => {
    state.visibleFinishedLimit += 100;
    renderTasks();
  });

  el.btnCancelAll.addEventListener("click", async () => {
    try {
      const res = await api("/api/tasks/cancel-all", { method: "POST" });
      if (res.cancelled > 0) {
        showToast(`已取消 ${res.cancelled} 個進行中或排隊中的任務`, "info");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  });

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
