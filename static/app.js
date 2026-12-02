/* 剪映网感音色库 · 配音工作台 */
(() => {
  "use strict";

  const VOICES = Array.isArray(window.VOICES) ? window.VOICES : [];
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const LS = {
    pins: "jv_pins_v2",
    selected: "jv_selected_v2",
    speed: "jv_speed_v2",
    draft: "jv_draft_v2",
    apiKey: "jv_api_key_v2",
    apiBase: "jv_api_base_v2",
    shelfCollapsed: "jv_shelf_collapsed_v1",
    textsCollapsed: "jv_texts_collapsed_v1",
    cloneTranscript: "jv_clone_transcript_v1",
    designPrompt: "jv_design_prompt_v1",
    designSample: "jv_design_sample_v1",
    playerRate: "jv_player_rate_v1",
    playerVolume: "jv_player_volume_v1",
    playerLoop: "jv_player_loop_v1",
    subsOpen: "jv_player_subs_v1",
    factoryMode: "jv_factory_mode_v1",
  };

  const esc = (s) =>
    String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));

  const readJSON = (key, fallback) => {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch { return fallback; }
  };
  const write = (key, value) => {
    try { localStorage.setItem(key, typeof value === "string" ? value : JSON.stringify(value)); } catch {}
  };

  // ---------- API 地址 ----------
  const params = new URLSearchParams(location.search);
  const API_BASE = (
    params.get("api") ||
    localStorage.getItem(LS.apiBase) ||
    window.VOICE_API_BASE ||
    (location.protocol.startsWith("http") ? location.origin : "http://127.0.0.1:8788")
  ).replace(/\/+$/, "");
  const apiKey = () => localStorage.getItem(LS.apiKey) || "";
  const apiHeaders = (extra = {}) => {
    const headers = { ...extra };
    if (apiKey()) headers["X-API-Key"] = apiKey();
    return headers;
  };
  const withKey = (url) => {
    const key = apiKey();
    if (!key) return url;
    return url + (url.includes("?") ? "&" : "?") + "key=" + encodeURIComponent(key);
  };
  const libraryUrl = (id, download = false) =>
    withKey(`${API_BASE}/api/library/${id}.mp3${download ? "?download=1" : ""}`);
  const PUBLIC_SITE = (API_BASE.includes("127.0.0.1") || API_BASE.includes("localhost"))
    ? "https://voice.jujuli.com.cn"
    : API_BASE;

  // ---------- 状态 ----------
  let pins = readJSON(LS.pins, []).filter((id) => VOICES.some((v) => v.id === id));
  let selectedId = localStorage.getItem(LS.selected) || "";
  if (selectedId && !VOICES.some((v) => v.id === selectedId) && !selectedId.startsWith("clone:")) {
    selectedId = "";
  }
  let filter = "all";
  let query = "";
  let generating = false;
  let resultUrl = "";
  let libraryItems = [];
  let shelfGroups = [];
  let shelfCollapsed = localStorage.getItem(LS.shelfCollapsed) === "1";
  let clones = [];
  let cloneModels = [];
  let tuningId = "";
  let sharedCloneApplied = false;
  let pendingAudio = null;
  let cloneCreating = false;
  let factoryMode = localStorage.getItem(LS.factoryMode) === "clone" ? "clone" : "design";
  let designCreating = false;
  let designSampleEdited = false;
  let designEngineReady = null;
  let recorder = null;
  let recordStream = null;
  let recordTimer = 0;
  let recordStarted = 0;
  let recordChunks = [];
  const cloneStatusById = new Map();

  const storedVolume = parseFloat(localStorage.getItem(LS.playerVolume) || "");
  const player = {
    audio: null,
    track: null,
    queue: [],
    sentences: [],
    active: -1,
    comparing: null,
    seeking: false,
    loading: false,
    rate: parseFloat(localStorage.getItem(LS.playerRate) || "1") || 1,
    volume: Number.isFinite(storedVolume) ? Math.min(1, Math.max(0, storedVolume)) : 0.8,
    lastVolume: 0.8,
    loop: localStorage.getItem(LS.playerLoop) === "1",
    subsOpen: localStorage.getItem(LS.subsOpen) === "1",
  };

  const byId = new Map(VOICES.map((v) => [v.id, v]));
  const selectedVoice = () => byId.get(selectedId) || null;
  const speedText = (s) => (s == null ? "" : `${String(Number(s)).replace(/0+$/, "").replace(/\.$/, "")}×`);

  const COMMON_SPEEDS = [0.8, 0.9, 1, 1.05, 1.1, 1.15, 1.2, 1.25, 1.3, 1.4, 1.5, 1.75, 2];

  // ---------- DOM ----------
  const grid = $("#grid");
  const empty = $("#empty");
  const countEl = $("#count");
  const pinCountEl = $("#pinCount");
  const listTitle = $("#listTitle");
  const queryEl = $("#query");
  const textEl = $("#text");
  const speedSel = $("#speedSel");
  const charCount = $("#charCount");
  const saveTextBtn = $("#saveTextBtn");
  const textsBtn = $("#textsBtn");
  const textsBtnCount = $("#textsBtnCount");
  const textsSection = $("#texts");
  const textsBody = $("#textsBody");
  const textsCount = $("#textsCount");
  const textsCollapse = $("#textsCollapse");
  const genHint = $("#genHint");
  const genBtn = $("#genBtn");
  const genLabel = $(".gen-label", genBtn);
  const picked = $("#picked");
  const pickedAvatar = $("#pickedAvatar");
  const pickedName = $("#pickedName");
  const pickedId = $("#pickedId");
  const result = $("#result");
  const resultMeta = $("#resultMeta");
  const resultError = $("#resultError");
  const download = $("#download");
  const toastEl = $("#toast");
  const apiDialog = $("#apiDialog");
  const shelf = $("#shelf");
  const shelfBody = $("#shelfBody");
  const shelfBtn = $("#shelfBtn");
  const shelfBtnCount = $("#shelfBtnCount");
  const shelfCount = $("#shelfCount");
  const shelfCollapse = $("#shelfCollapse");
  const shelfClear = $("#shelfClear");
  const openShelf = $("#openShelf");
  const playerDock = $("#playerDock");
  const playerToggle = $("#playerToggle");
  const playerTitle = $("#playerTitle");
  const playerSource = $("#playerSource");
  const playerSub = $("#playerSub");
  const playerCur = $("#playerCur");
  const playerDur = $("#playerDur");
  const playerSeek = $("#playerSeek");
  const playerRate = $("#playerRate");
  const playerLoop = $("#playerLoop");
  const playerMute = $("#playerMute");
  const playerVol = $("#playerVol");
  const playerSubBtn = $("#playerSubBtn");
  const playerDownload = $("#playerDownload");
  const playerBack = $("#playerBack");
  const playerFwd = $("#playerFwd");
  const playerSubs = $("#playerSubs");
  const subsBody = $("#subsBody");
  const subsMeta = $("#subsMeta");
  const subsClose = $("#subsClose");
  const libraryMain = $("#libraryMain");
  const factoryMain = $("#factoryMain");
  const factoryBtn = $("#factoryBtn");
  const factoryCount = $("#factoryCount");
  const factoryClose = $("#factoryClose");
  const cloneList = $("#cloneList");
  const cloneListCount = $("#cloneListCount");
  const cloneEmpty = $("#cloneEmpty");
  const cloneRefresh = $("#cloneRefresh");
  const cloneName = $("#cloneName");
  const cloneLang = $("#cloneLang");
  const cloneFile = $("#cloneFile");
  const cloneFileBtn = $("#cloneFileBtn");
  const recordBtn = $("#recordBtn");
  const recordStop = $("#recordStop");
  const recordTime = $("#recordTime");
  const cloneAudioMeta = $("#cloneAudioMeta");
  const cloneAudioWarn = $("#cloneAudioWarn");
  const cloneRefPlay = $("#cloneRefPlay");
  const cloneTranscript = $("#cloneTranscript");
  const cloneAutoPreview = $("#cloneAutoPreview");
  const cloneCreateBtn = $("#cloneCreateBtn");
  const cloneStatus = $("#cloneStatus");
  const cloneError = $("#cloneError");
  const factoryTabs = $("#factoryTabs");
  const designPane = $("#designPane");
  const clonePane = $("#clonePane");
  const designTips = $("#designTips");
  const cloneTips = $("#cloneTips");
  const designName = $("#designName");
  const designLang = $("#designLang");
  const designPrompt = $("#designPrompt");
  const designSample = $("#designSample");
  const designPresets = $("#designPresets");
  const designCreateBtn = $("#designCreateBtn");
  const designStatus = $("#designStatus");
  const designError = $("#designError");
  const designHint = $("#designHint");
  const designEngineNote = $("#designEngineNote");

  // ---------- 工具 ----------
  let toastTimer = 0;
  function toast(message) {
    toastEl.textContent = message;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 1800);
  }

  const fmtBytes = (n) => {
    n = Number(n) || 0;
    return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
  };

  const fmtTime = (iso) => {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const hm = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
    if (d.toDateString() === new Date().toDateString()) return `今天 ${hm}`;
    return `${d.getMonth() + 1}-${d.getDate()} ${hm}`;
  };

  async function copyText(text, okMessage = "已复制") {
    try {
      await navigator.clipboard.writeText(text);
      toast(okMessage);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); toast(okMessage); }
      catch { toast("复制失败，请手动选择"); }
      ta.remove();
    }
  }

  const shellQuote = (s) => `'${String(s).replace(/'/g, "'\\''")}'`;

  function curlFor(text, voice, speed) {
    const body = JSON.stringify({ text, voice, speed });
    return `curl -X POST ${shellQuote(API_BASE + "/api/tts")} \\\n` +
      `  -H 'Content-Type: application/json' \\\n` +
      `  -d ${shellQuote(body)} \\\n` +
      `  -o ${shellQuote((voice || "voice") + ".mp3")}`;
  }

  // ---------- 固定播放器 ----------
  function formatClock(sec) {
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    const total = Math.floor(sec);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const ss = total % 60;
    return h
      ? `${h}:${String(m).padStart(2, "0")}:${String(ss).padStart(2, "0")}`
      : `${m}:${String(ss).padStart(2, "0")}`;
  }

  function isPlayerPlaying() {
    return !!(player.audio && !player.audio.paused);
  }

  function ensureAudio() {
    if (player.audio) return player.audio;
    const audio = new Audio();
    audio.preload = "auto";
    audio.volume = player.volume;
    audio.playbackRate = player.rate;
    audio.loop = player.loop;
    audio.addEventListener("play", () => { updatePlayerTime(); updatePlayingUI(); });
    audio.addEventListener("pause", () => { updatePlayerTime(); updatePlayingUI(); });
    audio.addEventListener("timeupdate", updatePlayerTime);
    audio.addEventListener("loadedmetadata", () => { player.loading = false; updatePlayerTime(); });
    audio.addEventListener("durationchange", updatePlayerTime);
    audio.addEventListener("ended", () => {
      if (player.queue.length) {
        loadTrack(player.queue.shift(), { autoplay: true, keepQueue: true });
      } else {
        player.comparing = null;
        updatePlayerTime();
        updatePlayingUI();
      }
    });
    audio.addEventListener("error", () => {
      if (!audio.src) return;
      player.loading = false;
      toast("音频加载失败");
      updatePlayerTime();
      updatePlayingUI();
    });
    player.audio = audio;
    return audio;
  }

  function buildSentences(text) {
    const src = String(text || "").replace(/\r/g, "").trim();
    if (!src) return [];
    const parts = [];
    let buf = "";
    for (const ch of src) {
      buf += ch;
      if ("。！？!?；;…\n".includes(ch)) {
        if (buf.trim()) parts.push(buf.trim());
        buf = "";
      }
    }
    if (buf.trim()) parts.push(buf.trim());
    if (!parts.length) parts.push(src);
    const weights = parts.map((part) => Math.max(1, part.replace(/\s/g, "").length));
    const total = weights.reduce((a, b) => a + b, 0) || 1;
    let acc = 0;
    return parts.map((textPart, i) => {
      const start = acc / total;
      acc += weights[i];
      return { text: textPart, start, end: acc / total };
    });
  }

  function renderSubs() {
    const has = !!player.track;
    playerSubBtn.disabled = !has;
    playerSubBtn.classList.toggle("on", has && player.subsOpen);
    playerSubBtn.setAttribute("aria-pressed", String(has && player.subsOpen));
    const show = has && player.subsOpen;
    playerSubs.hidden = !show;
    if (!show) return;
    subsMeta.textContent = `${player.sentences.length} 句 · 按字数估算，点句子可跳转`;
    subsBody.innerHTML = player.sentences.length
      ? player.sentences.map((s, i) => `<p class="sub-line" data-i="${i}">${esc(s.text)}</p>`).join("")
      : `<p class="sub-line">（这段音频没有文案）</p>`;
    player.active = -1;
    updatePlayerTime();
  }

  function setActiveSentence(idx) {
    if (idx === player.active) return;
    player.active = idx;
    $$(".sub-line", subsBody).forEach((el) => {
      el.classList.toggle("active", Number(el.dataset.i) === idx);
    });
    const s = player.sentences[idx];
    if (s) {
      playerSub.textContent = s.text;
      if (player.subsOpen) {
        const el = $(`.sub-line[data-i="${idx}"]`, subsBody);
        if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    } else if (player.track) {
      playerSub.textContent = (player.track.text || player.track.title || "").slice(0, 90);
    }
  }

  function updatePlayerTime() {
    const audio = player.audio;
    const dur = audio && Number.isFinite(audio.duration) ? audio.duration : 0;
    const cur = audio ? audio.currentTime || 0 : 0;
    playerCur.textContent = formatClock(cur);
    playerDur.textContent = player.loading && !dur ? "…" : formatClock(dur);
    if (!player.seeking) playerSeek.value = dur ? String(Math.round((cur / dur) * 1000)) : "0";
    const playing = audio && !audio.paused;
    playerToggle.textContent = playing ? "❚❚" : "▶";
    playerToggle.setAttribute("aria-label", playing ? "暂停" : "播放");
    if (player.sentences.length && dur > 0) {
      const frac = Math.min(0.999999, cur / dur);
      let idx = player.sentences.findIndex((s) => frac < s.end);
      if (idx < 0) idx = player.sentences.length - 1;
      setActiveSentence(idx);
    } else if (player.track) {
      setActiveSentence(-1);
    }
  }

  function setPlayerEnabled(enabled) {
    [playerToggle, playerSeek, playerRate, playerLoop, playerMute, playerVol,
      playerSubBtn, playerBack, playerFwd].forEach((el) => {
      if (el) el.disabled = !enabled;
    });
    playerDock.classList.toggle("is-empty", !enabled);
    if (!enabled) {
      playerToggle.textContent = "▶";
      playerSeek.value = "0";
      playerCur.textContent = "0:00";
      playerDur.textContent = "0:00";
    }
  }

  function updatePlayerMeta() {
    const t = player.track;
    if (!t) {
      playerTitle.textContent = "还没有载入音频";
      playerSource.hidden = true;
      playerSub.textContent = "生成配音或点试听，都会在这条播放器里播放";
      playerDownload.hidden = true;
      setPlayerEnabled(false);
      return;
    }
    playerTitle.textContent = t.title || "音频";
    playerSource.hidden = !t.source;
    playerSource.textContent = t.source || "";
    playerSub.textContent = (t.text || t.title || "").slice(0, 90);
    playerRate.value = String(player.rate);
    playerLoop.classList.toggle("on", player.loop);
    playerVol.value = String(Math.round(player.volume * 100));
    playerMute.textContent = (player.audio && player.audio.muted) || player.volume === 0 ? "🔇" : "🔊";
    const hasDownload = t.kind === "generated" || t.kind === "library";
    playerDownload.hidden = !hasDownload;
    if (t.kind === "generated") {
      playerDownload.href = t.url;
      playerDownload.download = t.downloadName || "voice.mp3";
    } else if (t.kind === "library") {
      playerDownload.href = t.downloadUrl || t.url;
      playerDownload.download = "";
    }
    setPlayerEnabled(true);
  }

  function updateCardPlayback() {
    $$(".card", grid).forEach((card) => {
      const on = player.track?.kind === "preview"
        && player.track.voiceId === card.dataset.id
        && isPlayerPlaying();
      card.classList.toggle("playing", on);
      const b = $(".preview", card);
      if (b && !b.disabled) b.textContent = on ? "⏸ 播放中" : "▶ 试听";
    });
  }

  function loadTrack(track, { autoplay = true, keepQueue = false } = {}) {
    const audio = ensureAudio();
    const old = player.track;
    if (!keepQueue) {
      player.queue = [];
      player.comparing = null;
    }
    if (old && old.revoke && old.url !== track.url) {
      setTimeout(() => URL.revokeObjectURL(old.url), 1500);
    }
    player.track = track;
    player.active = -1;
    player.loading = true;
    player.sentences = buildSentences(track.text || "");
    audio.src = track.url;
    audio.playbackRate = player.rate;
    audio.volume = player.volume;
    audio.loop = player.loop;
    updatePlayerMeta();
    renderSubs();
    updatePlayerTime();
    updatePlayingUI();
    if (autoplay) {
      audio.play().catch(() => {
        toast("已载入播放器，点播放开始");
        updatePlayingUI();
      });
    }
  }

  function togglePlay() {
    if (!player.track) { toast("还没有载入音频"); return; }
    const audio = ensureAudio();
    if (audio.paused) {
      if (audio.ended || (Number.isFinite(audio.duration) && audio.currentTime >= audio.duration - 0.05)) {
        audio.currentTime = 0;
      }
      audio.play().catch(() => toast("播放失败"));
    } else {
      audio.pause();
    }
  }

  function pausePlayer() {
    if (player.audio) player.audio.pause();
  }

  function seekTo(sec) {
    const audio = player.audio;
    if (!audio || !Number.isFinite(audio.duration)) return;
    audio.currentTime = Math.max(0, Math.min(audio.duration, sec));
    updatePlayerTime();
  }

  function skipBy(delta) {
    if (!player.audio) return;
    seekTo((player.audio.currentTime || 0) + delta);
  }

  function setRate(rate) {
    player.rate = rate;
    if (player.audio) player.audio.playbackRate = rate;
    write(LS.playerRate, String(rate));
    playerRate.value = String(rate);
  }

  function setVolume(value) {
    const audio = ensureAudio();
    player.volume = Math.min(1, Math.max(0, value));
    audio.volume = player.volume;
    if (player.volume > 0) {
      audio.muted = false;
      player.lastVolume = player.volume;
    }
    playerVol.value = String(Math.round(player.volume * 100));
    playerMute.textContent = player.volume === 0 ? "🔇" : "🔊";
    write(LS.playerVolume, String(player.volume));
  }

  function toggleMute() {
    if (!player.track) return;
    if (player.volume > 0) {
      player.lastVolume = player.volume;
      setVolume(0);
    } else {
      setVolume(player.lastVolume || 0.8);
    }
  }

  function toggleLoop() {
    player.loop = !player.loop;
    if (player.audio) player.audio.loop = player.loop;
    playerLoop.classList.toggle("on", player.loop);
    write(LS.playerLoop, player.loop ? "1" : "0");
  }

  function toggleSubs(force) {
    if (!player.track) { toast("先播放一段音频"); return; }
    player.subsOpen = typeof force === "boolean" ? force : !player.subsOpen;
    write(LS.subsOpen, player.subsOpen ? "1" : "0");
    renderSubs();
  }

  function initPlayerControls() {
    ensureAudio();
    playerRate.value = String(player.rate);
    playerVol.value = String(Math.round(player.volume * 100));
    playerLoop.classList.toggle("on", player.loop);
    playerToggle.addEventListener("click", togglePlay);
    playerBack.addEventListener("click", () => skipBy(-5));
    playerFwd.addEventListener("click", () => skipBy(5));
    playerSeek.addEventListener("input", () => {
      player.seeking = true;
      const dur = player.audio && Number.isFinite(player.audio.duration) ? player.audio.duration : 0;
      if (dur) seekTo((Number(playerSeek.value) / 1000) * dur);
    });
    playerSeek.addEventListener("change", () => {
      player.seeking = false;
      updatePlayerTime();
    });
    playerRate.addEventListener("change", () => setRate(parseFloat(playerRate.value) || 1));
    playerLoop.addEventListener("click", toggleLoop);
    playerMute.addEventListener("click", toggleMute);
    playerVol.addEventListener("input", () => setVolume((Number(playerVol.value) || 0) / 100));
    playerSubBtn.addEventListener("click", () => toggleSubs());
    subsClose.addEventListener("click", () => toggleSubs(false));
    subsBody.addEventListener("click", (e) => {
      const line = e.target.closest(".sub-line");
      if (!line) return;
      const idx = Number(line.dataset.i);
      const s = player.sentences[idx];
      if (s && player.audio && Number.isFinite(player.audio.duration)) {
        seekTo(s.start * player.audio.duration);
      }
    });
    setPlayerEnabled(false);
  }

  // ---------- 音色卡片 ----------
  function sortedVoices() {
    const base = VOICES.map((v, i) => ({ v, i }));
    base.sort((a, b) => {
      const pa = pins.indexOf(a.v.id);
      const pb = pins.indexOf(b.v.id);
      if (pa !== -1 && pb !== -1) return pa - pb;
      if (pa !== -1) return -1;
      if (pb !== -1) return 1;
      return a.i - b.i;
    });
    return base.map((x) => x.v);
  }

  function matches(v) {
    if (filter === "pinned" && !pins.includes(v.id)) return false;
    if (filter === "sp" && v.speed == null) return false;
    if (filter === "男" && v.gender !== "男") return false;
    if (filter === "女" && v.gender !== "女") return false;
    if (!["all", "pinned", "sp", "男", "女"].includes(filter) && v.category !== filter) return false;
    if (!query) return true;
    const hay = `${v.name} ${v.id} ${v.desc || ""} ${v.category || ""}`.toLowerCase();
    return hay.includes(query);
  }

  function cardHTML(v) {
    const isPinned = pins.includes(v.id);
    const isSelected = v.id === selectedId;
    const dead = !!v.dead;
    const classes = ["card"];
    if (isPinned) classes.push("pinned");
    if (isSelected) classes.push("selected");
    if (dead) classes.push("dead");
    const speed = v.speed != null
      ? `<span class="speed-badge" title="推荐倍速">${speedText(v.speed)}</span>` : "";
    const fallback = v.category && v.category !== "其他" ? v.category : "暂无场景标注";
    const desc = v.desc
      ? `<p class="desc">${esc(v.desc)}</p>`
      : `<p class="desc muted">${esc(fallback)}</p>`;
    return `<article class="${classes.join(" ")}" data-id="${esc(v.id)}">
      <button class="pin${isPinned ? " on" : ""}" type="button" data-act="pin"
        aria-pressed="${isPinned}" title="${isPinned ? "取消置顶" : "置顶这个音色"}"
        aria-label="${isPinned ? "取消置顶" : "置顶"} ${esc(v.name)}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4h6l-.7 5.2 2.7 2.3v1.5H7v-1.5l2.7-2.3L9 4Z"></path><path d="M12 13v7"></path></svg>
      </button>
      <div class="card-top">
        <h3>${esc(v.name)}</h3>
        ${v.gender ? `<span class="gender">${esc(v.gender)}</span>` : ""}
        ${speed}
      </div>
      <button class="sid" type="button" data-act="copy-id" title="点击复制 speaker_id">${esc(v.id)}</button>
      ${desc}
      <div class="acts">
        <button class="preview" type="button" data-act="preview" ${dead ? "disabled" : ""}>${dead ? "无样本" : "▶ 试听"}</button>
        <button class="pick${isSelected ? " on" : ""}" type="button" data-act="pick" ${dead ? "disabled" : ""}>${isSelected ? "已选" : "选用"}</button>
      </div>
    </article>`;
  }

  function render() {
    const list = sortedVoices().filter(matches);
    grid.innerHTML = list.map(cardHTML).join("");
    empty.hidden = list.length > 0;
    countEl.textContent = `显示 ${list.length} / ${VOICES.length}`;
    pinCountEl.textContent = pins.length;
    listTitle.textContent =
      filter === "all" ? "全部音色" :
      filter === "pinned" ? "置顶音色" :
      filter === "sp" ? "有推荐倍速" :
      filter === "男" ? "男声" : filter === "女" ? "女声" : filter;
    updateCardPlayback();
  }

  // ---------- 选中音色 ----------
  function buildSpeedOptions(current) {
    const values = new Set(COMMON_SPEEDS);
    if (current != null) values.add(Number(current));
    const list = Array.from(values).sort((a, b) => a - b);
    speedSel.innerHTML = list.map((s) => {
      const label = `${String(Number(s)).replace(/0+$/, "").replace(/\.$/, "")}×`;
      return `<option value="${s}">${label}</option>`;
    }).join("");
    const saved = parseFloat(localStorage.getItem(LS.speed) || "");
    const v = selectedVoice();
    const want = Number.isFinite(saved) ? saved : (v && v.speed != null ? v.speed : 1);
    speedSel.value = String(want);
    if (speedSel.selectedIndex < 0) speedSel.value = "1";
  }

  function updatePicked(setSpeed) {
    const v = selectedVoice();
    if (!v) {
      picked.classList.remove("has");
      pickedAvatar.textContent = "?";
      pickedName.textContent = "还没有选音色";
      pickedId.textContent = "在下面点「选用」，或先输入文案";
      genBtn.disabled = true;
      genHint.textContent = "先选一个音色";
      return;
    }
    picked.classList.add("has");
    pickedAvatar.textContent = (v.name || "?").trim().slice(0, 1);
    pickedName.textContent = v.name;
    pickedId.textContent = v.clone ? (v.design ? "创作音色 · " : "克隆音色 · ") + v.cloneId : v.id;
    if (setSpeed) {
      const s = v.speed != null ? v.speed : 1;
      buildSpeedOptions(s);
      speedSel.value = String(s);
      write(LS.speed, String(s));
    }
    updateGenerateState();
  }

  function updateGenerateState() {
    const v = selectedVoice();
    if (!v) { genBtn.disabled = true; genHint.textContent = "先选一个音色"; return; }
    const n = textEl.value.trim().length;
    if (!n) { genBtn.disabled = true; genHint.textContent = "输入文案后即可生成"; return; }
    if (v.clone && n > CLONE_MAX_TEXT) {
      genBtn.disabled = true;
      genHint.textContent = `自建音色单次最多 ${CLONE_MAX_TEXT} 字，请分段生成`;
      return;
    }
    genBtn.disabled = generating;
    genHint.textContent = v.clone
      ? (v.design ? `创作音色生成约 20–90 秒，请稍等` : `克隆音色生成约 20–90 秒，请稍等`)
      : `将用 ${v.name} · ${speedSel.value}× 生成`;
  }

  function pickVoice(id) {
    const v = byId.get(id);
    if (!v || v.dead) return;
    selectedId = id;
    write(LS.selected, id);
    updatePicked(true);
    render();
    toast(`已选 ${v.name}`);
    const composer = $("#composer");
    composer.scrollIntoView({ behavior: "smooth", block: "center" });
    if (window.matchMedia("(min-width: 601px)").matches) {
      setTimeout(() => textEl.focus({ preventScroll: true }), 320);
    }
  }

  // ---------- 置顶 ----------
  function togglePin(id) {
    const v = byId.get(id);
    if (!v) return;
    const i = pins.indexOf(id);
    if (i >= 0) {
      pins.splice(i, 1);
      toast(`已取消置顶 ${v.name}`);
    } else {
      pins.unshift(id);
      toast(`已置顶 ${v.name}，排到最前`);
    }
    write(LS.pins, pins);
    render();
  }

  // ---------- 试听 ----------
  function playPreview(id) {
    const v = byId.get(id);
    if (!v || !v.preview) return;
    if (player.track?.kind === "preview" && player.track.voiceId === id && isPlayerPlaying()) {
      pausePlayer();
      return;
    }
    loadTrack({
      kind: "preview",
      voiceId: id,
      url: v.preview,
      title: `${v.name} · 试听`,
      source: "试听",
      text: "今天给你看个好东西。",
      speed: v.speed != null ? v.speed : 1,
    }, { autoplay: true });
  }

  // ---------- 试听架 ----------
  function updateShelfBadge() {
    const n = libraryItems.length;
    shelfBtnCount.textContent = String(n);
    shelfBtn.classList.toggle("has", n > 0);
    shelfCount.textContent = String(n);
  }

  function groupLibrary() {
    const map = new Map();
    for (const item of libraryItems) {
      const key = item.text || "";
      if (!map.has(key)) map.set(key, { text: key, items: [] });
      map.get(key).items.push(item);
    }
    const groups = Array.from(map.values());
    groups.forEach((g) => g.items.sort((a, b) =>
      String(a.created_at || "").localeCompare(String(b.created_at || ""))));
    const latest = (g) => Math.max(...g.items.map((i) =>
      Date.parse(i.updated_at || i.created_at || 0) || 0));
    groups.sort((a, b) => latest(b) - latest(a));
    return groups;
  }

  function updatePlayingUI() {
    if (!shelfBody) return;
    const playing = isPlayerPlaying();
    $$(".take", shelfBody).forEach((t) => {
      const on = player.track?.kind === "library" && player.track.id === t.dataset.id && playing;
      t.classList.toggle("playing", on);
      const b = $(".take-play", t);
      if (b) b.textContent = on ? "❚❚" : "▶";
    });
    $$(".shelf-group", shelfBody).forEach((g, idx) => {
      const b = $('[data-act="compare"]', g);
      if (b) b.textContent = (player.comparing === idx && playing) ? "■ 停止对比" : "▶ 顺序对比";
    });
    updateCardPlayback();
  }

  function renderShelf() {
    shelfGroups = groupLibrary();
    updateShelfBadge();
    if (!libraryItems.length) {
      shelf.hidden = true;
      shelfBody.innerHTML = "";
      return;
    }
    shelf.hidden = false;
    shelf.classList.toggle("collapsed", shelfCollapsed);
    shelfCollapse.textContent = shelfCollapsed ? "展开" : "收起";
    shelfBody.innerHTML = shelfGroups.map((group, gi) => {
      const takes = group.items.map((item) => {
        const on = player.track?.kind === "library" && player.track.id === item.id;
        const dur = item.duration ? `${Number(item.duration).toFixed(1)}s` : "";
        return `<div class="take${on ? " playing" : ""}" data-id="${esc(item.id)}">
          <button class="take-play" type="button" data-act="play" aria-label="播放 ${esc(item.voice_name)}">${on ? "❚❚" : "▶"}</button>
          <div class="take-main">
            <div class="take-line"><strong>${esc(item.voice_name)}</strong><span class="take-speed">${speedText(item.speed || 1)}</span><span class="take-dur">${dur}</span></div>
            <div class="take-meta">${fmtBytes(item.bytes)} · ${fmtTime(item.updated_at)}</div>
          </div>
          <div class="take-actions">
            <button class="mini" type="button" data-act="retry" title="把这段文案和音色放回上方，再生成一版">换这个音色</button>
            <a class="mini" data-act="download" href="${esc(libraryUrl(item.id, true))}">下载</a>
            <button class="mini ghost-danger" type="button" data-act="delete">删除</button>
          </div>
        </div>`;
      }).join("");
      return `<article class="shelf-group" data-g="${gi}">
        <div class="shelf-text-row">
          <button class="shelf-text" type="button" data-act="toggle-text" title="点击展开/收起文案">${esc(group.text) || "（空文案）"}</button>
          <div class="shelf-text-actions">
            <span class="take-dur">${group.items.length} 个音色</span>
            <button class="mini" type="button" data-act="copy-text">复制文案</button>
            <button class="mini primary" type="button" data-act="compare">▶ 顺序对比</button>
          </div>
        </div>
        <div class="takes">${takes}</div>
      </article>`;
    }).join("");
    updatePlayingUI();
  }

  async function loadLibrary() {
    try {
      const res = await fetch(`${API_BASE}/api/library`, { headers: apiHeaders() });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      libraryItems = Array.isArray(data.items) ? data.items : [];
    } catch {
      libraryItems = [];
    }
    if (player.track?.kind === "library" && !libraryItems.some((i) => i.id === player.track.id)) {
      stopShelf();
    }
    renderShelf();
  }

  function libraryTrack(item, text) {
    return {
      kind: "library",
      id: item.id,
      url: libraryUrl(item.id),
      title: `${item.voice_name} · ${speedText(item.speed || 1)}`,
      source: "试听架",
      text: text || item.text || "",
      speed: item.speed != null ? item.speed : 1,
      downloadUrl: libraryUrl(item.id, true),
      downloadName: `${item.voice_name}_${item.speed || 1}x.mp3`,
    };
  }

  function stopShelf() {
    pausePlayer();
    player.queue = [];
    player.comparing = null;
    updatePlayingUI();
  }

  function playTake(item, text) {
    if (player.track?.kind === "library" && player.track.id === item.id && isPlayerPlaying()) {
      pausePlayer();
      return;
    }
    loadTrack(libraryTrack(item, text), { autoplay: true });
  }

  function toggleGroupPlay(gi) {
    const group = shelfGroups[gi];
    if (!group || !group.items.length) return;
    if (player.comparing === gi && isPlayerPlaying()) {
      stopShelf();
      return;
    }
    const tracks = group.items.map((item) => libraryTrack(item, group.text));
    loadTrack(tracks[0], { autoplay: true });
    player.comparing = gi;
    player.queue = tracks.slice(1);
    updatePlayingUI();
  }

  function focusShelf() {
    if (!libraryItems.length) {
      toast("还没有存下的音频，生成后会自动进试听架");
      return;
    }
    if (shelfCollapsed) {
      shelfCollapsed = false;
      write(LS.shelfCollapsed, "0");
      renderShelf();
    }
    shelf.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function useTake(item, text) {
    const voice = byId.get(item.voice_id);
    if (!voice) { toast("这个音色已经不在库里了"); return; }
    selectedId = voice.id;
    write(LS.selected, voice.id);
    textEl.value = text || item.text || "";
    write(LS.draft, textEl.value);
    charCount.textContent = `${textEl.value.length} / 2000`;
    const sp = item.speed != null ? item.speed : 1;
    buildSpeedOptions(sp);
    speedSel.value = String(sp);
    write(LS.speed, String(sp));
    updatePicked(false);
    render();
    updateGenerateState();
    $("#composer").scrollIntoView({ behavior: "smooth", block: "center" });
    if (window.matchMedia("(min-width: 601px)").matches) {
      setTimeout(() => textEl.focus({ preventScroll: true }), 320);
    }
    toast(`已切到 ${voice.name}，直接点生成就是新版本`);
  }

  async function deleteTake(item) {
    if (!confirm(`删除「${item.voice_name}」这条配音？`)) return;
    if (player.track?.kind === "library" && player.track.id === item.id) stopShelf();
    try {
      const res = await fetch(`${API_BASE}/api/library/${item.id}`, {
        method: "DELETE", headers: apiHeaders(),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      await loadLibrary();
      toast("已删除");
    } catch (err) {
      toast(`删除失败：${err.message}`);
    }
  }

  async function clearShelf() {
    if (!libraryItems.length) return;
    if (!confirm(`清空试听架里的 ${libraryItems.length} 条音频？`)) return;
    stopShelf();
    try {
      const res = await fetch(`${API_BASE}/api/library`, { method: "DELETE", headers: apiHeaders() });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await loadLibrary();
      toast("试听架已清空");
    } catch (err) {
      toast(`清空失败：${err.message}`);
    }
  }

  // ---------- 音色工厂 ----------
  const CLONE_MAX_TEXT = 300;
  const DESIGN_DEMO = {
    zh: "你好，这是一段用文字创作出来的声音。",
    en: "Hello, this is a voice created from a description.",
    ja: "こんにちは。テキストから生まれた声です。",
    ko: "안녕하세요. 텍스트로 만든 목소리입니다.",
  };
  const designDemoText = (lang) => DESIGN_DEMO[lang] || DESIGN_DEMO.zh;
  const isDesign = (c) => c && c.kind === "design";
  const kindLabel = (c) => (isDesign(c) ? "创作" : "克隆");

  function cloneDemoText(c) {
    if (isDesign(c) && c.sample_text) return c.sample_text;
    const name = c.name || "我";
    if (isDesign(c)) return designDemoText(c.language);
    if (c.language === "en") return `Hello, this is ${name}. This is my cloned voice. How does it sound?`;
    if (c.language === "ja") return `こんにちは、${name}です。これは私のクローン音声です。`;
    if (c.language === "ko") return `안녕하세요, ${name}입니다. 제 복제 음성입니다.`;
    return `你好，我是${name}。这是我的克隆音色，听听像不像。`;
  }

  function syncCloneVoices() {
    const alive = new Set(clones.map((c) => "clone:" + c.id));
    for (const key of Array.from(byId.keys())) {
      if (key.startsWith("clone:") && !alive.has(key)) byId.delete(key);
    }
    for (const c of clones) {
      const design = isDesign(c);
      byId.set("clone:" + c.id, {
        id: "clone:" + c.id,
        cloneId: c.id,
        clone: true,
        design,
        name: c.name,
        speed: 1,
        gender: null,
        category: design ? "创作" : "克隆",
        desc: design
          ? `${c.prompt || "文字创作音色"} · ${c.language_label || "中文"}`
          : `克隆音色 · ${c.language_label || "中文"}`,
        preview: c.preview_url ? withKey(API_BASE + c.preview_url) : null,
        dead: false,
      });
    }
    if (selectedId.startsWith("clone:") && !byId.has(selectedId)) {
      selectedId = "";
      write(LS.selected, "");
      updatePicked(false);
    } else if (selectedId && byId.has(selectedId)) {
      updatePicked(false);
    }
    factoryCount.textContent = String(clones.length);
    factoryBtn.classList.toggle("has", clones.length > 0);
    cloneListCount.textContent = String(clones.length);
  }

  function updateDesignEngineNote() {
    if (!designEngineNote) return;
    if (designEngineReady === true) {
      designEngineNote.textContent = "本地引擎就绪 · Qwen3-TTS VoiceDesign 1.7B · 描述和样本不会离开这台 Mac";
      designEngineNote.classList.remove("warn");
    } else if (designEngineReady === false) {
      designEngineNote.textContent = "创作引擎未安装：先在 voice-studio 里运行 ./install-clone.sh";
      designEngineNote.classList.add("warn");
    } else {
      designEngineNote.textContent = "本地引擎 · Qwen3-TTS VoiceDesign · 描述和样本不会离开这台 Mac";
      designEngineNote.classList.remove("warn");
    }
  }

  async function loadClones() {
    try {
      const res = await fetch(`${API_BASE}/api/clones`, { headers: apiHeaders() });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      clones = Array.isArray(data.items) ? data.items : [];
      if (typeof data.design_engine === "boolean") designEngineReady = data.design_engine;
      if (Array.isArray(data.clone_models)) cloneModels = data.clone_models;
      if (data.clone_model) {
        const modelEl = $("#cloneModelName");
        if (modelEl) {
          modelEl.textContent = String(data.clone_model).split("/").pop();
          modelEl.title = String(data.clone_model);
        }
      }
      updateDesignEngineNote();
      updateDesignCreateState();
    } catch {
      /* 保留已有列表，不要因为一次网络失败清空 */
    }
    syncCloneVoices();
    renderClones();
    if (!sharedCloneApplied) {
      sharedCloneApplied = true;
      const sharedId = params.get("clone");
      if (sharedId) {
        const c = clones.find((x) => x.id === sharedId);
        if (c) {
          selectedId = "clone:" + c.id;
          write(LS.selected, selectedId);
          syncCloneVoices();
          updatePicked(true);
          render();
          toast(`已选中${kindLabel(c)}音色 ${c.name}`);
        } else {
          toast("这条音色不存在或已被删除");
        }
      }
    }
  }

  function cloneShareUrl(c) {
    try {
      const url = new URL(PUBLIC_SITE);
      url.searchParams.set("clone", c.id);
      return url.toString();
    } catch {
      return `${PUBLIC_SITE}/?clone=${encodeURIComponent(c.id)}`;
    }
  }

  function cloneTuneHtml(c) {
    const p = c.params || {};
    const models = cloneModels.length
      ? cloneModels
      : [{ key: "standard", label: "标准 · 0.6B", ready: true }];
    const opts = models.map((m) => {
      const on = (c.model || "standard") === m.key;
      return `<option value="${esc(m.key)}"${on ? " selected" : ""}${m.ready ? "" : " disabled"}>${esc(m.label)}${m.ready ? "" : " · " + esc(m.reason || "不可用")}</option>`;
    }).join("");
    const field = (key, label, min, max, step, val, hint) => `<label class="tune-field">
        <span>${label}<em data-tune-val="${key}">${val}</em></span>
        <input type="range" min="${min}" max="${max}" step="${step}" value="${val}" data-tune-param="${key}" aria-label="${label}">
        <i>${hint}</i>
      </label>`;
    return `<div class="clone-tune">
      <div class="tune-grid">
        <label class="tune-field tune-model"><span>模型</span>
          <select data-tune-model>${opts}</select>
          <i>8bit 更自然但慢一些；1.7B 需要 16GB 内存</i>
        </label>
        ${field("temperature", "语气起伏", 0.5, 1.2, 0.05, p.temperature ?? 0.9, "低更稳，高更活")}
        ${field("top_p", "稳定性", 0.7, 1, 0.01, p.top_p ?? 1, "越低越保守")}
        ${field("repetition_penalty", "防重复", 1, 1.2, 0.01, p.repetition_penalty ?? 1.05, "卡顿、复读就调高")}
      </div>
      <div class="tune-actions">
        <span class="tune-hint">改完点「保存并重新试听」，用同一句文案 A/B 对比</span>
        <button class="mini" type="button" data-act="tune-cancel">取消</button>
        <button class="mini" type="button" data-act="tune-save">保存</button>
        <button class="mini primary" type="button" data-act="tune-save-preview">保存并重新试听</button>
      </div>
    </div>`;
  }

  function renderClones() {
    cloneListCount.textContent = String(clones.length);
    cloneEmpty.hidden = clones.length > 0;
    cloneList.innerHTML = clones.map((c) => {
      const design = isDesign(c);
      const st = cloneStatusById.get(c.id);
      const busy = st && st.busy;
      const statusText = st ? st.text : (c.preview_url ? "试听已就绪" : "还没有试听");
      const actions = [];
      if (c.preview_url) {
        actions.push(`<button class="mini" type="button" data-act="play">▶ 试听</button>`);
      } else {
        actions.push(`<button class="mini primary" type="button" data-act="preview-gen" ${busy ? "disabled" : ""}>生成试听</button>`);
      }
      actions.push(`<button class="mini" type="button" data-act="ref">${design ? "样本" : "参考"}</button>`);
      if (!design) actions.push(`<button class="mini" type="button" data-act="tune" aria-expanded="${c.id === tuningId}">调节</button>`);
      actions.push(`<button class="mini primary" type="button" data-act="use">用这个音色</button>`);
      if (design) actions.push(`<button class="mini" type="button" data-act="reuse">复用描述</button>`);
      actions.push(`<button class="mini" type="button" data-act="share">复制链接</button>`);
      actions.push(`<button class="mini ghost-danger" type="button" data-act="delete">删除</button>`);
      const meta = design
        ? `${esc(c.language_label || "中文")} · 样本 ${Number(c.ref_duration || 0).toFixed(1)}s · ${fmtTime(c.created_at)}`
        : `${esc(c.language_label || "中文")} · 参考 ${Number(c.ref_duration || 0).toFixed(1)}s${c.model === "hq" ? " · 1.7B" : ""} · ${fmtTime(c.created_at)}`;
      const promptLine = design && c.prompt
        ? `<div class="clone-prompt" title="${esc(c.prompt)}">${esc(c.prompt)}</div>`
        : "";
      const tunePanel = !design && c.id === tuningId ? cloneTuneHtml(c) : "";
      return `<article class="clone-card" data-id="${esc(c.id)}">
        <div class="clone-avatar">${esc((c.name || "?").slice(0, 1))}</div>
        <div class="clone-info">
          <h3><span>${esc(c.name)}</span><span class="clone-badge${design ? " design" : ""}">${design ? "创作" : "克隆"}</span></h3>
          <div class="clone-meta">${meta}</div>
          ${promptLine}
          <div class="clone-status${st && st.error ? " error" : ""}">${esc(statusText)}</div>
        </div>
        <div class="clone-actions">${actions.join("")}</div>
        ${tunePanel}
      </article>`;
    }).join("");
  }

  async function pollCloneJob(jobId, onTick, timeoutMs = 900000) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      const res = await fetch(`${API_BASE}/api/clones/jobs/${jobId}`, { headers: apiHeaders() });
      if (!res.ok) {
        let message = `任务查询失败（HTTP ${res.status}）`;
        try {
          const data = await res.json();
          if (data.error) message = data.error;
        } catch {}
        throw new Error(message);
      }
      const data = await res.json();
      const job = data.job;
      if (onTick) onTick(job);
      if (job.status === "done") return job;
      if (job.status === "error") throw new Error(job.error || "任务失败");
      await new Promise((r) => setTimeout(r, 1500));
    }
    throw new Error("任务超时");
  }

  async function pollDesignJob(jobId, onTick, timeoutMs = 1800000) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      const res = await fetch(`${API_BASE}/api/designs/jobs/${jobId}`, { headers: apiHeaders() });
      if (!res.ok) {
        let message = `任务查询失败（HTTP ${res.status}）`;
        try {
          const data = await res.json();
          if (data.error) message = data.error;
        } catch {}
        throw new Error(message);
      }
      const data = await res.json();
      const job = data.job;
      if (onTick) onTick(job);
      if (job.status === "done") return job;
      if (job.status === "error") throw new Error(job.error || "音色创作失败");
      await new Promise((r) => setTimeout(r, 1500));
    }
    throw new Error("音色创作超时");
  }

  function playClonePreview(c) {
    if (!c.preview_url) return;
    loadTrack({
      kind: "preview",
      voiceId: "clone:" + c.id,
      url: withKey(API_BASE + c.preview_url),
      title: `${c.name} · ${kindLabel(c)}试听`,
      source: `${kindLabel(c)}试听`,
      text: cloneDemoText(c),
      speed: 1,
    }, { autoplay: true });
  }

  function playCloneRef(c) {
    if (!c.ref_url) { toast("没有参考音频"); return; }
    loadTrack({
      kind: "clone-ref",
      voiceId: "clone:" + c.id,
      url: withKey(API_BASE + c.ref_url),
      title: `${c.name} · ${isDesign(c) ? "创作样本" : "参考音频"}`,
      source: isDesign(c) ? "样本" : "参考",
      text: "",
      speed: 1,
    }, { autoplay: true });
  }

  async function startClonePreview(c, { play = true } = {}) {
    const st = cloneStatusById.get(c.id);
    if (st && st.busy) return;
    cloneStatusById.set(c.id, { text: "正在提交试听任务…", busy: true, error: false });
    renderClones();
    try {
      const res = await fetch(`${API_BASE}/api/clones/${c.id}/preview`, {
        method: "POST", headers: apiHeaders({ "Content-Type": "application/json" }), body: "{}",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      const done = await pollCloneJob(data.job.id, (job) => {
        cloneStatusById.set(c.id, {
          text: job.status === "queued" ? "排队中…" : `试听生成中… ${job.elapsed}s`,
          busy: true, error: false,
        });
        renderClones();
      });
      cloneStatusById.set(c.id, { text: `试听已生成 · ${done.elapsed}s`, busy: false, error: false });
      await loadClones();
      const updated = clones.find((x) => x.id === c.id);
      if (play && updated && updated.preview_url && !factoryMain.hidden) playClonePreview(updated);
    } catch (err) {
      cloneStatusById.set(c.id, { text: `试听失败：${err.message}`, busy: false, error: true });
      toast(`试听生成失败：${err.message}`);
    }
    renderClones();
  }

  async function saveCloneSettings(card, c, { preview = false } = {}) {
    const modelSel = card.querySelector("[data-tune-model]");
    const params = {};
    card.querySelectorAll("[data-tune-param]").forEach((inp) => {
      params[inp.dataset.tuneParam] = Number(inp.value);
    });
    const buttons = card.querySelectorAll("[data-act^='tune-']");
    buttons.forEach((b) => { b.disabled = true; });
    const label = card.querySelector('[data-act="tune-save-preview"]');
    if (label) label.textContent = "保存中…";
    try {
      const res = await fetch(`${API_BASE}/api/clones/${c.id}/settings`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ model: modelSel ? modelSel.value : c.model, params }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      const idx = clones.findIndex((x) => x.id === c.id);
      if (idx >= 0) clones[idx] = data.item;
      tuningId = "";
      renderClones();
      toast("参数已保存，下次生成生效");
      if (preview) {
        const updated = clones.find((x) => x.id === c.id);
        if (updated) startClonePreview(updated);
      }
    } catch (err) {
      toast(`保存失败：${(err && err.message) || err}`);
      buttons.forEach((b) => { b.disabled = false; });
      if (label) label.textContent = "保存并重新试听";
    }
  }

  async function deleteClone(c) {
    if (!confirm(`删除${kindLabel(c)}音色「${c.name}」？已生成的音频仍保留在试听架。`)) return;
    try {
      const res = await fetch(`${API_BASE}/api/clones/${c.id}`, { method: "DELETE", headers: apiHeaders() });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      clones = clones.filter((x) => x.id !== c.id);
      cloneStatusById.delete(c.id);
      if (selectedId === "clone:" + c.id) {
        selectedId = "";
        write(LS.selected, "");
      }
      syncCloneVoices();
      renderClones();
      updatePicked(false);
      updateGenerateState();
      toast("已删除音色");
    } catch (err) {
      toast(`删除失败：${err.message}`);
    }
  }

  function useClone(c) {
    selectedId = "clone:" + c.id;
    write(LS.selected, selectedId);
    syncCloneVoices();
    updatePicked(true);
    closeFactory();
    render();
    $("#composer").scrollIntoView({ behavior: "smooth", block: "center" });
    if (window.matchMedia("(min-width: 601px)").matches) {
      setTimeout(() => textEl.focus({ preventScroll: true }), 320);
    }
    toast(`已选${kindLabel(c)}音色 ${c.name}`);
  }

  function updateDesignCreateState() {
    const name = designName.value.trim();
    const prompt = designPrompt.value.trim();
    const sample = designSample.value.trim();
    const engineBlocked = designEngineReady === false;
    designCreateBtn.disabled = designCreating || engineBlocked
      || !name || prompt.length < 4 || sample.length < 8;
    designCreateBtn.textContent = designCreating ? "创作中…" : "创作音色";
    if (engineBlocked && !designCreating) designHint.textContent = "创作引擎未安装，先运行 install-clone.sh";
    else if (!designCreating && designHint.textContent.startsWith("创作引擎未安装")) {
      designHint.textContent = "生成约 30–120 秒 · 本地模型";
    }
  }

  function switchFactoryMode(mode, { focus = true } = {}) {
    factoryMode = mode === "clone" ? "clone" : "design";
    write(LS.factoryMode, factoryMode);
    $$(".factory-tab", factoryTabs).forEach((tab) => {
      const on = tab.dataset.mode === factoryMode;
      tab.classList.toggle("on", on);
      tab.setAttribute("aria-selected", String(on));
    });
    designPane.hidden = factoryMode !== "design";
    clonePane.hidden = factoryMode !== "clone";
    designTips.hidden = factoryMode !== "design";
    cloneTips.hidden = factoryMode !== "clone";
    if (focus) {
      setTimeout(() => {
        if (factoryMode === "design") designName.focus({ preventScroll: true });
        else cloneName.focus({ preventScroll: true });
      }, 160);
    }
  }

  async function createDesign() {
    if (designCreateBtn.disabled || designCreating) return;
    const name = designName.value.trim();
    const prompt = designPrompt.value.trim();
    const sample_text = designSample.value.trim();
    const language = designLang.value;
    designCreating = true;
    designError.hidden = true;
    designError.textContent = "";
    designStatus.textContent = "正在提交创作任务…";
    designHint.textContent = "已提交，准备加载本地模型";
    updateDesignCreateState();
    try {
      const res = await fetch(`${API_BASE}/api/designs`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ name, prompt, sample_text, language }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `请求失败（HTTP ${res.status}）`);
      const done = await pollDesignJob(data.job.id, (job) => {
        if (job.status === "queued") {
          designStatus.textContent = "排队中（本地模型一次只跑一个）…";
        } else {
          designStatus.textContent = `正在创作音色… ${job.elapsed}s${job.elapsed < 20 ? "（首次会加载模型）" : ""}`;
        }
        designHint.textContent = `任务 ${String(job.id).slice(0, 6)} · 本地创作中`;
      });
      if (done.item) {
        clones = clones.filter((x) => x.id !== done.item.id);
        clones.unshift(done.item);
        syncCloneVoices();
        renderClones();
        const created = clones.find((x) => x.id === done.item.id) || done.item;
        designStatus.textContent = `已创作「${created.name}」 · ${done.elapsed}s`;
        designHint.textContent = "可以用这个音色配音了；想调整就改描述再创作一版";
        toast(`音色「${created.name}」创作完成`);
        if (created.preview_url && !factoryMain.hidden) playClonePreview(created);
        await loadClones();
      } else {
        designStatus.textContent = `创作完成 · ${done.elapsed}s`;
      }
    } catch (err) {
      designError.hidden = false;
      designError.textContent = (err && err.message) || "音色创作失败，请稍后重试";
      designStatus.textContent = "";
      designHint.textContent = "生成约 30–120 秒 · 本地模型";
    } finally {
      designCreating = false;
      updateDesignCreateState();
    }
  }

  function reuseDesign(c) {
    switchFactoryMode("design");
    designName.value = c.name || "";
    designLang.value = c.language || "zh";
    designPrompt.value = c.prompt || "";
    designSample.value = c.sample_text || designDemoText(designLang.value);
    designSampleEdited = true;
    designError.hidden = true;
    designError.textContent = "";
    designStatus.textContent = `已带回「${c.name}」的描述，改完可以再创作一版。`;
    updateDesignCreateState();
    designPrompt.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => designPrompt.focus({ preventScroll: true }), 260);
  }

  function openFactory() {
    closePreviewRecording();
    libraryMain.hidden = true;
    factoryMain.hidden = false;
    factoryBtn.setAttribute("aria-pressed", "true");
    factoryBtn.classList.add("active");
    document.title = "音色工厂 · 剪映网感音色库";
    try { history.replaceState(null, "", "#factory"); } catch {}
    window.scrollTo({ top: 0, behavior: "smooth" });
    switchFactoryMode(factoryMode);
    loadClones();
  }

  function closeFactory() {
    closePreviewRecording();
    factoryMain.hidden = true;
    libraryMain.hidden = false;
    factoryBtn.setAttribute("aria-pressed", "false");
    factoryBtn.classList.remove("active");
    document.title = "剪映网感音色库 · 配音工作台";
    try { history.replaceState(null, "", location.pathname + location.search); } catch {}
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function updateCloneCreateState() {
    const name = cloneName.value.trim();
    const transcript = cloneTranscript.value.trim();
    const tooShort = pendingAudio && pendingAudio.duration && pendingAudio.duration < 3;
    const tooLong = pendingAudio && pendingAudio.duration && pendingAudio.duration > 30;
    const tooBig = pendingAudio && pendingAudio.blob.size > 12 * 1024 * 1024;
    cloneCreateBtn.disabled = cloneCreating || !pendingAudio || !name || transcript.length < 4
      || tooShort || tooLong || tooBig;
    cloneCreateBtn.textContent = cloneCreating ? "创建中…" : "创建克隆音色";
    if (pendingAudio) {
      const warnings = [];
      if (tooShort) warnings.push("参考音频太短，至少 3 秒");
      if (tooLong) warnings.push("参考音频太长，最多 30 秒");
      if (tooBig) warnings.push("文件超过 12MB");
      cloneAudioWarn.textContent = warnings.join(" · ");
    }
  }

  function setPendingAudio(blob, name, duration) {
    if (pendingAudio && pendingAudio.url) URL.revokeObjectURL(pendingAudio.url);
    pendingAudio = { blob, name, duration, url: URL.createObjectURL(blob) };
    cloneAudioMeta.textContent = `${name} · ${duration ? duration.toFixed(1) + "s" : "时长未知"} · ${fmtBytes(blob.size)}`;
    cloneRefPlay.disabled = false;
    cloneAudioWarn.textContent = "";
    updateCloneCreateState();
  }

  function clearPendingAudio() {
    if (pendingAudio && pendingAudio.url) URL.revokeObjectURL(pendingAudio.url);
    pendingAudio = null;
    cloneFile.value = "";
    cloneAudioMeta.textContent = "wav / mp3 / m4a / ogg · 3–30 秒 · ≤12MB";
    cloneAudioWarn.textContent = "";
    cloneRefPlay.disabled = true;
    updateCloneCreateState();
  }

  function resetCloneForm() {
    clearPendingAudio();
    cloneName.value = "";
    cloneTranscript.value = "";
    cloneError.hidden = true;
    cloneError.textContent = "";
    cloneStatus.textContent = "";
    updateCloneCreateState();
  }

  function cloneDurationOf(blob) {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(blob);
      const a = new Audio();
      let done = false;
      const finish = (v) => {
        if (done) return;
        done = true;
        URL.revokeObjectURL(url);
        resolve(v);
      };
      a.onloadedmetadata = () => finish(Number.isFinite(a.duration) ? a.duration : 0);
      a.onerror = () => finish(0);
      setTimeout(() => finish(0), 5000);
      a.src = url;
    });
  }

  function readBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
  }

  async function createClone() {
    if (cloneCreateBtn.disabled || cloneCreating) return;
    const name = cloneName.value.trim();
    const transcript = cloneTranscript.value.trim();
    if (!pendingAudio) { toast("先上传或录制参考音频"); return; }
    cloneCreating = true;
    cloneError.hidden = true;
    cloneStatus.textContent = "正在读取音频…";
    updateCloneCreateState();
    try {
      const b64 = await readBase64(pendingAudio.blob);
      cloneStatus.textContent = "正在创建音色（校对逐字稿约 10–30 秒）…";
      const res = await fetch(`${API_BASE}/api/clones`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          name, transcript, language: cloneLang.value, audio_base64: b64,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      const item = data.item;
      clones.unshift(item);
      syncCloneVoices();
      renderClones();
      resetCloneForm();
      if (item.transcript_source === "auto") {
        const pct = Math.round((item.transcript_match || 0) * 100);
        cloneStatus.textContent = `已创建「${item.name}」 · 你填的逐字稿和音频对不上（相似度 ${pct}%），已按音频原话自动校对`;
        toast("逐字稿已按音频自动校对");
      } else {
        cloneStatus.textContent = `已创建「${item.name}」。`;
        toast("克隆音色创建成功");
      }
      if (cloneAutoPreview.checked) startClonePreview(item);
    } catch (err) {
      cloneError.hidden = false;
      cloneError.textContent = err.message;
      cloneStatus.textContent = "";
    } finally {
      cloneCreating = false;
      updateCloneCreateState();
    }
  }

  function stopRecording() {
    if (recordTimer) { clearInterval(recordTimer); recordTimer = 0; }
    recordBtn.hidden = false;
    recordStop.hidden = true;
    recordStop.classList.remove("recording");
    recordTime.textContent = "0:00";
    if (recorder && recorder.state !== "inactive") {
      try { recorder.stop(); } catch {}
    }
    if (recordStream) {
      recordStream.getTracks().forEach((t) => t.stop());
      recordStream = null;
    }
  }

  function closePreviewRecording() {
    if (recorder && recorder.state !== "inactive") stopRecording();
  }

  async function startRecording() {
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      toast("当前浏览器不支持录音，请改用上传");
      return;
    }
    try {
      recordStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      cloneAudioWarn.textContent = "麦克风权限被拒绝，请改用上传";
      return;
    }
    const types = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
    const mime = types.find((t) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) || "";
    try {
      recorder = mime ? new MediaRecorder(recordStream, { mimeType: mime }) : new MediaRecorder(recordStream);
    } catch {
      toast("录音初始化失败，请改用上传");
      recordStream.getTracks().forEach((t) => t.stop());
      recordStream = null;
      return;
    }
    recordChunks = [];
    recorder.ondataavailable = (e) => { if (e.data && e.data.size) recordChunks.push(e.data); };
    recorder.onstop = () => {
      const blob = new Blob(recordChunks, { type: recorder.mimeType || "audio/webm" });
      const ext = (recorder.mimeType || "").includes("mp4") ? "m4a" : "webm";
      const duration = (Date.now() - recordStarted) / 1000;
      recorder = null;
      if (blob.size > 0) {
        setPendingAudio(blob, `录音_${new Date().toISOString().slice(11, 19).replace(/:/g, "-")}.${ext}`, duration);
      }
    };
    recordStarted = Date.now();
    recorder.start();
    recordBtn.hidden = true;
    recordStop.hidden = false;
    recordStop.classList.add("recording");
    recordTimer = setInterval(() => {
      const seconds = Math.floor((Date.now() - recordStarted) / 1000);
      recordTime.textContent = formatClock(seconds);
      if (seconds >= 30) stopRecording();
    }, 250);
  }

  async function handleCloneFile(file) {
    if (!file) return;
    if (file.size > 12 * 1024 * 1024) {
      cloneAudioWarn.textContent = "文件超过 12MB，请换一个短一点的样本";
      return;
    }
    const looksAudio = (file.type || "").startsWith("audio/")
      || /\.(wav|mp3|m4a|ogg|aac|webm|flac)$/i.test(file.name || "");
    if (!looksAudio) {
      cloneAudioWarn.textContent = "请选择音频文件（wav / mp3 / m4a / ogg）";
      return;
    }
    const duration = await cloneDurationOf(file);
    setPendingAudio(file, file.name || "参考音频", duration);
    cloneFile.value = "";
  }

  function initFactory() {
    factoryBtn.addEventListener("click", openFactory);
    factoryClose.addEventListener("click", closeFactory);
    cloneRefresh.addEventListener("click", loadClones);
    factoryTabs.addEventListener("click", (e) => {
      const tab = e.target.closest(".factory-tab");
      if (tab) switchFactoryMode(tab.dataset.mode);
    });
    designPresets.addEventListener("click", (e) => {
      const chip = e.target.closest(".prompt-chip");
      if (!chip) return;
      designPrompt.value = chip.dataset.prompt || chip.textContent.trim();
      designPrompt.dispatchEvent(new Event("input", { bubbles: true }));
      designPrompt.focus();
    });
    designName.addEventListener("input", updateDesignCreateState);
    designPrompt.addEventListener("input", () => {
      write(LS.designPrompt, designPrompt.value);
      updateDesignCreateState();
    });
    designSample.addEventListener("input", () => {
      designSampleEdited = true;
      write(LS.designSample, designSample.value);
      updateDesignCreateState();
    });
    designLang.addEventListener("change", () => {
      if (!designSampleEdited) designSample.value = designDemoText(designLang.value);
      updateDesignCreateState();
    });
    designCreateBtn.addEventListener("click", createDesign);
    $("#copySite").addEventListener("click", () => copyText(PUBLIC_SITE, "站点链接已复制"));
    $("#copyApi").addEventListener("click", () => copyText(API_BASE, "API 地址已复制"));
    cloneFileBtn.addEventListener("click", () => cloneFile.click());
    cloneFile.addEventListener("change", async () => {
      const file = cloneFile.files && cloneFile.files[0];
      if (file) await handleCloneFile(file);
    });
    const drop = $("#cloneDrop");
    ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => {
      e.preventDefault();
      drop.classList.add("drag");
    }));
    ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => {
      e.preventDefault();
      drop.classList.remove("drag");
    }));
    drop.addEventListener("drop", async (e) => {
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) await handleCloneFile(file);
    });
    cloneName.addEventListener("input", updateCloneCreateState);
    cloneTranscript.addEventListener("input", () => {
      write(LS.cloneTranscript, cloneTranscript.value);
      updateCloneCreateState();
    });
    cloneCreateBtn.addEventListener("click", createClone);
    cloneRefPlay.addEventListener("click", () => {
      if (!pendingAudio) return;
      loadTrack({
        kind: "clone-ref",
        url: pendingAudio.url,
        title: `${cloneName.value.trim() || "参考音频"} · 参考`,
        source: "参考",
        text: "",
        speed: 1,
      }, { autoplay: true });
    });
    recordBtn.addEventListener("click", startRecording);
    recordStop.addEventListener("click", stopRecording);
    cloneList.addEventListener("click", (e) => {
      const el = e.target.closest("[data-act]");
      if (!el) return;
      const card = el.closest(".clone-card");
      if (!card) return;
      const c = clones.find((x) => x.id === card.dataset.id);
      if (!c) return;
      const act = el.dataset.act;
      if (act === "play") playClonePreview(c);
      else if (act === "preview-gen") startClonePreview(c);
      else if (act === "ref") playCloneRef(c);
      else if (act === "use") useClone(c);
      else if (act === "reuse") reuseDesign(c);
      else if (act === "share") copyText(cloneShareUrl(c), "音色链接已复制");
      else if (act === "delete") deleteClone(c);
      else if (act === "tune") {
        tuningId = tuningId === c.id ? "" : c.id;
        renderClones();
      } else if (act === "tune-cancel") {
        tuningId = "";
        renderClones();
      } else if (act === "tune-save") {
        saveCloneSettings(card, c, { preview: false });
      } else if (act === "tune-save-preview") {
        saveCloneSettings(card, c, { preview: true });
      }
    });
    cloneList.addEventListener("input", (e) => {
      const inp = e.target.closest("[data-tune-param]");
      if (!inp) return;
      const out = inp.closest(".tune-field") ? inp.closest(".tune-field").querySelector("[data-tune-val]") : null;
      if (out) out.textContent = inp.value;
    });
    updateCloneCreateState();
    const savedTranscript = localStorage.getItem(LS.cloneTranscript);
    if (savedTranscript) cloneTranscript.value = savedTranscript;
    const savedPrompt = localStorage.getItem(LS.designPrompt);
    if (savedPrompt) designPrompt.value = savedPrompt;
    const savedSample = localStorage.getItem(LS.designSample);
    if (savedSample) { designSample.value = savedSample; designSampleEdited = true; }
    if (!designSample.value.trim()) designSample.value = designDemoText(designLang.value);
    updateDesignCreateState();
    switchFactoryMode(factoryMode, { focus: false });
    if (location.hash === "#factory") openFactory();
  }

  // ---------- 生成 ----------
  async function generate() {
    const v = selectedVoice();
    const text = textEl.value.trim();
    if (!v) { toast("先选一个音色"); return; }
    if (!text) { toast("先输入文案"); textEl.focus(); return; }
    if (generating) return;
    // 用过的文案自动进文案库，下次点一下就调回来
    saveText(text, { silent: true });
    if (v.clone) return generateClone(v, text);

    generating = true;
    genBtn.classList.add("loading");
    genLabel.textContent = "生成中…";
    genBtn.disabled = true;
    result.hidden = false;
    resultError.hidden = true;
    resultError.textContent = "";
    resultMeta.textContent = `正在用 ${v.name} 生成…`;
    openShelf.hidden = true;

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 180000);
    const started = performance.now();
    try {
      const res = await fetch(`${API_BASE}/api/tts`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          text, voice: v.id, speed: parseFloat(speedSel.value) || 1, save: true,
        }),
        signal: controller.signal,
      });
      if (!res.ok) {
        let message = `请求失败（HTTP ${res.status}）`;
        try {
          const data = await res.json();
          if (data && data.error) message = data.error;
        } catch {}
        throw new Error(message);
      }
      const blob = await res.blob();
      if (!blob.size) throw new Error("服务端返回了空音频");
      resultUrl = URL.createObjectURL(blob);
      const dlName = `${v.name}_${speedSel.value}x_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.mp3`;
      loadTrack({
        kind: "generated",
        url: resultUrl,
        title: `${v.name} · ${speedSel.value}×`,
        source: "刚生成",
        text,
        speed: parseFloat(speedSel.value) || 1,
        downloadName: dlName,
        revoke: true,
      }, { autoplay: true });

      const seconds = ((performance.now() - started) / 1000).toFixed(1);
      const size = blob.size > 1024 * 1024
        ? `${(blob.size / 1024 / 1024).toFixed(1)} MB`
        : `${Math.max(1, Math.round(blob.size / 1024))} KB`;
      const cache = res.headers.get("X-Cache") === "HIT" ? " · 命中缓存" : "";
      const saved = res.headers.get("X-Saved") === "1";
      const savedSuffix = saved ? " · 已存入试听架" : "";
      if (saved) {
        openShelf.hidden = false;
        loadLibrary();
      }
      resultMeta.textContent = `${v.name} · ${speedSel.value}× · ${size} · ${seconds}s${cache}${savedSuffix} · 已载入下方播放器`;
      download.href = resultUrl;
      download.download = dlName;
    } catch (err) {
      const message = err && err.name === "AbortError"
        ? "生成超时（超过 3 分钟），请缩短文案后重试"
        : (err && err.message) || "生成失败，请稍后重试";
      resultError.textContent = message;
      resultError.hidden = false;
      resultMeta.textContent = "生成失败";
    } finally {
      clearTimeout(timer);
      generating = false;
      genBtn.classList.remove("loading");
      genLabel.textContent = "生成配音";
      updateGenerateState();
    }
  }

  async function generateClone(v, text) {
    const kind = v.design ? "创作" : "克隆";
    if (text.length > CLONE_MAX_TEXT) {
      toast(`自建音色单次最多 ${CLONE_MAX_TEXT} 字，请分段生成`);
      return;
    }
    if (generating) return;
    const speed = parseFloat(speedSel.value) || 1;
    generating = true;
    genBtn.classList.add("loading");
    genLabel.textContent = `${kind}中…`;
    genBtn.disabled = true;
    result.hidden = false;
    resultError.hidden = true;
    resultError.textContent = "";
    resultMeta.textContent = `正在用 ${v.name} ${kind}音色生成…`;
    openShelf.hidden = true;
    const started = performance.now();
    try {
      const res = await fetch(`${API_BASE}/api/clones/${v.cloneId}/tts`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ text, speed, save: true }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `请求失败（HTTP ${res.status}）`);
      const done = await pollCloneJob(data.job.id, (job) => {
        resultMeta.textContent = job.status === "queued"
          ? `${v.name} · 排队中…`
          : `${v.name} · ${kind}中… ${job.elapsed}s`;
        genHint.textContent = job.status === "queued" ? "任务排队中…" : `${kind}音色生成中… ${job.elapsed}s`;
      });
      if (!done.audio_url) throw new Error("任务没有返回音频");
      const audioRes = await fetch(withKey(API_BASE + done.audio_url), { headers: apiHeaders() });
      if (!audioRes.ok) throw new Error(`音频下载失败（HTTP ${audioRes.status}）`);
      const blob = await audioRes.blob();
      if (!blob.size) throw new Error("返回了空音频");
      resultUrl = URL.createObjectURL(blob);
      const dlName = `${v.name}_${kind}_${speed}x_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.mp3`;
      loadTrack({
        kind: "generated",
        url: resultUrl,
        title: `${v.name} · ${speed}×`,
        source: kind,
        text,
        speed,
        downloadName: dlName,
        revoke: true,
      }, { autoplay: true });
      const seconds = ((performance.now() - started) / 1000).toFixed(1);
      const size = fmtBytes(blob.size);
      const savedSuffix = done.library_id ? " · 已存入试听架" : "";
      if (done.library_id) {
        openShelf.hidden = false;
        loadLibrary();
      }
      resultMeta.textContent = `${v.name} · ${speed}× · ${size} · ${seconds}s · ${kind}生成${savedSuffix} · 已载入下方播放器`;
      download.href = resultUrl;
      download.download = dlName;
    } catch (err) {
      const message = (err && err.message) || `${kind}生成失败，请稍后重试`;
      resultError.textContent = message;
      resultError.hidden = false;
      resultMeta.textContent = `${kind}生成失败`;
    } finally {
      generating = false;
      genBtn.classList.remove("loading");
      genLabel.textContent = "生成配音";
      updateGenerateState();
    }
  }

  // ---------- 筛选 ----------
  function setFilter(next) {
    filter = next;
    $$("#chips .chip").forEach((c) => {
      const on = c.dataset.f === filter;
      c.classList.toggle("on", on);
      c.setAttribute("aria-selected", String(on));
    });
    render();
  }

  // ---------- API 文档 ----------
  function fillApiDocs() {
    const base = API_BASE;
    $("#apiBase").textContent = base;
    const v = selectedVoice();
    const fullText = textEl.value.trim() || "今天给你看个好东西";
    const text = fullText.length > 80 ? fullText.slice(0, 80) + "…" : fullText;
    const voice = v ? v.name : "熊二";
    const speed = parseFloat(speedSel.value) || (v && v.speed) || 1;

    $("#curlExample").textContent = curlFor(text, voice, speed);
    $("#teaserCurl").textContent = `curl -X POST ${base}/api/tts -d '{"text":"${text.slice(0, 12)}${text.length > 12 ? "…" : ""}","voice":"${voice}"}'`;
    $("#teaserCurl").dataset.full = curlFor(text, voice, speed);

    $("#pyExample").textContent = `import json
import urllib.request

BASE = ${JSON.stringify(base)}
body = json.dumps({
    "text": ${JSON.stringify(text)},
    "voice": ${JSON.stringify(voice)},
    "speed": ${JSON.stringify(speed)},
}).encode("utf-8")

req = urllib.request.Request(
    BASE + "/api/tts",
    data=body,
    headers={"Content-Type": "application/json"},
)
# 如果系统代理拦截了 localhost，用下面这行绕过代理：
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(req) as resp, open(${JSON.stringify(voice + ".mp3")}, "wb") as f:
    f.write(resp.read())
print("saved", ${JSON.stringify(voice + ".mp3")})`;

    $("#jsExample").textContent = `const res = await fetch(${JSON.stringify(base + "/api/tts")}, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    text: ${JSON.stringify(text)},
    voice: ${JSON.stringify(voice)},
    speed: ${JSON.stringify(speed)},
  }),
});
if (!res.ok) throw new Error((await res.json()).error);

const blob = await res.blob();
const url = URL.createObjectURL(blob);   // 直接播放
new Audio(url).play();
// 或下载：const a = document.createElement("a"); a.href = url; a.download = "voice.mp3"; a.click();`;

    fetch(`${API_BASE}/api/config`).then((r) => r.json()).then((cfg) => {
      $("#keyBlock").hidden = !cfg.auth;
      $("#dialogNote").textContent =
        `生成时传 save=true 会存入试听架（网页端默认自动保存，试听架在服务端持久化，换设备也在）。` +
        `同一 IP 每分钟最多 30 次请求；音频已做 −16 LUFS 响度归一。voice 支持中文名或 speaker_id。` +
        (cfg.auth ? " 当前服务已开启 API Key 校验，请在下方填写。" : " 当前服务未开启 API Key，可直接调用。") +
        " 置顶与选中状态只保存在当前浏览器。";
    }).catch(() => {});
  }

  // ---------- 事件 ----------
  grid.addEventListener("click", (e) => {
    const act = e.target.closest("[data-act]");
    if (!act) return;
    const card = act.closest(".card");
    if (!card) return;
    const id = card.dataset.id;
    const kind = act.dataset.act;
    if (kind === "pin") togglePin(id);
    else if (kind === "pick") pickVoice(id);
    else if (kind === "preview") playPreview(id, act);
    else if (kind === "copy-id") {
      const v = byId.get(id);
      copyText(v.id, `已复制 ${v.id}`);
    }
  });

  $("#chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (chip) setFilter(chip.dataset.f);
  });

  queryEl.addEventListener("input", () => {
    query = queryEl.value.trim().toLowerCase();
    render();
  });

  textEl.addEventListener("input", () => {
    const n = textEl.value.length;
    charCount.textContent = `${n} / 2000`;
    write(LS.draft, textEl.value);
    updateGenerateState();
  });

  speedSel.addEventListener("change", () => {
    write(LS.speed, speedSel.value);
    updateGenerateState();
  });

  genBtn.addEventListener("click", generate);

  $("#copyCurl").addEventListener("click", () => {
    const v = selectedVoice();
    if (!v) return;
    copyText(curlFor(textEl.value.trim() || "今天给你看个好东西", v.name, parseFloat(speedSel.value) || 1), "curl 调用代码已复制");
  });

  $("#teaserCopy").addEventListener("click", () => {
    const code = $("#teaserCurl").dataset.full || $("#teaserCurl").textContent;
    copyText(code, "调用代码已复制");
  });

  picked.addEventListener("click", () => {
    $(".library").scrollIntoView({ behavior: "smooth", block: "start" });
    setTimeout(() => queryEl.focus({ preventScroll: true }), 320);
  });

  const openDialog = () => {
    fillApiDocs();
    if (typeof apiDialog.showModal === "function") apiDialog.showModal();
    else apiDialog.setAttribute("open", "");
  };
  $("#apiBtn").addEventListener("click", openDialog);
  $("#apiBtn2").addEventListener("click", openDialog);
  $("#dialogClose").addEventListener("click", () => apiDialog.close());
  apiDialog.addEventListener("click", (e) => {
    if (e.target === apiDialog) apiDialog.close();
  });

  apiDialog.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-copy]");
    if (!btn) return;
    const el = document.getElementById(btn.dataset.copy);
    if (el) copyText(el.textContent, "已复制");
  });

  // API Key 保存
  document.addEventListener("click", (e) => {
    if (e.target.id === "saveKey") {
      const val = $("#apiKeyInput").value.trim();
      if (val) { localStorage.setItem(LS.apiKey, val); toast("API Key 已保存"); }
      else { localStorage.removeItem(LS.apiKey); toast("已清除 API Key"); }
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && document.activeElement !== textEl && document.activeElement !== queryEl) {
      e.preventDefault();
      queryEl.focus();
    }
    if (e.key === "Escape") {
      if (apiDialog.open) return;
      pausePlayer();
      if (document.activeElement === queryEl) { queryEl.blur(); }
    }
  });

  // ---------- 试听架事件 ----------
  shelfBody.addEventListener("click", (e) => {
    const el = e.target.closest("[data-act]");
    if (!el) return;
    const act = el.dataset.act;
    if (act === "toggle-text") {
      el.classList.toggle("open");
      return;
    }
    const groupEl = el.closest(".shelf-group");
    const gi = groupEl ? Number(groupEl.dataset.g) : -1;
    const group = shelfGroups[gi];
    if (act === "copy-text" && group) { copyText(group.text, "文案已复制"); return; }
    if (act === "compare" && group) { toggleGroupPlay(gi); return; }
    const take = el.closest(".take");
    if (!take) return;
    const item = libraryItems.find((i) => i.id === take.dataset.id);
    if (!item) return;
    if (act === "play") playTake(item, group ? group.text : item.text);
    else if (act === "retry") useTake(item, group ? group.text : item.text);
    else if (act === "delete") deleteTake(item);
  });

  shelfBtn.addEventListener("click", focusShelf);
  openShelf.addEventListener("click", focusShelf);
  shelfCollapse.addEventListener("click", () => {
    shelfCollapsed = !shelfCollapsed;
    write(LS.shelfCollapsed, shelfCollapsed ? "1" : "0");
    renderShelf();
    if (!shelfCollapsed) shelf.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  shelfClear.addEventListener("click", clearShelf);

  // ---------- 文案库（服务端保存，换设备也能调出来） ----------
  let savedTexts = [];
  let textsCollapsed = localStorage.getItem(LS.textsCollapsed) === "1";

  function updateTextsBadge() {
    textsBtnCount.textContent = String(savedTexts.length);
    textsCount.textContent = String(savedTexts.length);
    textsBtn.classList.toggle("has", savedTexts.length > 0);
  }

  function renderTexts() {
    updateTextsBadge();
    if (!savedTexts.length) {
      textsSection.hidden = true;
      textsBody.innerHTML = "";
      return;
    }
    textsSection.hidden = false;
    textsSection.classList.toggle("collapsed", textsCollapsed);
    textsCollapse.textContent = textsCollapsed ? "展开" : "收起";
    textsBody.innerHTML = savedTexts.map((t) => `<article class="shelf-group" data-id="${esc(t.id)}">
      <div class="shelf-text-row">
        <button class="shelf-text" type="button" data-act="open" title="点击展开/收起全文">${esc(t.text)}</button>
        <div class="shelf-text-actions">
          <span class="take-dur">${Number(t.chars) || 0} 字 · ${fmtTime(t.updated_at)}</span>
          <button class="mini" type="button" data-act="copy">复制</button>
          <button class="mini primary" type="button" data-act="fill">填入</button>
          <button class="mini ghost-danger" type="button" data-act="delete">删除</button>
        </div>
      </div>
    </article>`).join("");
  }

  async function loadTexts() {
    try {
      const res = await fetch(`${API_BASE}/api/texts`, { headers: apiHeaders() });
      const data = await res.json();
      if (res.ok && Array.isArray(data.items)) savedTexts = data.items;
    } catch {}
    renderTexts();
  }

  function fillText(text) {
    textEl.value = text;
    charCount.textContent = `${text.length} / 2000`;
    write(LS.draft, text);
    updateGenerateState();
    textEl.scrollIntoView({ behavior: "smooth", block: "center" });
    textEl.focus({ preventScroll: true });
    toast("文案已填回输入框");
  }

  async function saveText(text, opts = {}) {
    const value = String(text || "").trim();
    const silent = !!opts.silent;
    if (!value) {
      if (!silent) toast("先输入文案");
      return null;
    }
    try {
      const res = await fetch(`${API_BASE}/api/texts`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ text: value }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      await loadTexts();
      if (!silent) toast("已存入文案库，随时点「文案库」调出来");
      return data.item || null;
    } catch (err) {
      if (!silent) toast(`保存失败：${err.message || err}`);
      return null;
    }
  }

  async function deleteText(item) {
    try {
      const res = await fetch(`${API_BASE}/api/texts/${item.id}`, {
        method: "DELETE",
        headers: apiHeaders(),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      savedTexts = savedTexts.filter((t) => t.id !== item.id);
      renderTexts();
      toast("已从文案库删除");
    } catch (err) {
      toast(`删除失败：${err.message || err}`);
    }
  }

  textsBody.addEventListener("click", (e) => {
    const el = e.target.closest("[data-act]");
    const row = el && el.closest("[data-id]");
    if (!el || !row) return;
    const item = savedTexts.find((t) => t.id === row.dataset.id);
    if (!item) return;
    const act = el.dataset.act;
    if (act === "open") el.classList.toggle("open");
    else if (act === "copy") copyText(item.text, "文案已复制");
    else if (act === "fill") fillText(item.text);
    else if (act === "delete") deleteText(item);
  });

  saveTextBtn.addEventListener("click", () => saveText(textEl.value));

  textsBtn.addEventListener("click", () => {
    if (!savedTexts.length) {
      toast("文案库还是空的：输入文案后点「存入文案库」");
      return;
    }
    textsCollapsed = false;
    write(LS.textsCollapsed, "0");
    renderTexts();
    textsSection.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  textsCollapse.addEventListener("click", () => {
    textsCollapsed = !textsCollapsed;
    write(LS.textsCollapsed, textsCollapsed ? "1" : "0");
    renderTexts();
  });

  // ---------- 初始化 ----------
  function init() {
    initPlayerControls();
    const draft = localStorage.getItem(LS.draft);
    if (draft) textEl.value = draft;
    charCount.textContent = `${textEl.value.length} / 2000`;
    buildSpeedOptions(null);
    updatePicked(false);
    const v = selectedVoice();
    if (v) {
      const saved = parseFloat(localStorage.getItem(LS.speed) || "");
      speedSel.value = String(Number.isFinite(saved) ? saved : (v.speed != null ? v.speed : 1));
      if (speedSel.selectedIndex < 0) speedSel.value = "1";
    }
    updateGenerateState();
    render();

    loadLibrary();
    loadTexts();
    initFactory();
    loadClones();

    fetch(`${API_BASE}/api/health`)
      .then((r) => r.json())
      .then((data) => {
        const el = $("#health");
        el.classList.add("ok");
        el.title = `服务在线 · ${data.voices} 个音色 · v${data.version}`;
        $("span", el).textContent = `${data.voices} 音色 · 在线`;
      })
      .catch(() => {
        const el = $("#health");
        el.classList.add("err");
        $("span", el).textContent = "离线";
        el.title = "无法连接配音服务";
      });

    // 预填充 API 示例
    const fallbackVoice = selectedVoice() || { name: "熊二" };
    $("#teaserCurl").dataset.full = curlFor(
      textEl.value.trim() || "今天给你看个好东西",
      fallbackVoice.name,
      parseFloat(speedSel.value) || 1
    );
  }

  init();
})();
