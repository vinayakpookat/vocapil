(() => {
  const LEVELS = ["A1", "A2", "B1", "B2"];
  const SLOTS = ["morning", "afternoon", "night"];
  const SLOT_LABEL = { morning: "🌅 Morning", afternoon: "☀️ Afternoon", night: "🌙 Night" };
  const STORAGE_LEARNED = "vocabpil_learned_v1";
  const STORAGE_CACHE = "vocabpil_data_cache_v1";
  const REMOTE_DATA_BASE = "https://raw.githubusercontent.com/vinayakpookat/vocapil/main/docs/data";
  const IS_APK = Boolean(window.AndroidBridge) || window.location.hostname === "appassets.androidplatform.net";

  const state = {
    wordsData: { days: {} },
    storiesData: { stories: {}, revisions: {} },
    meta: {},
    serverMode: false,
    geminiReady: false,
    tab: "today",
    selectedDate: "",
    selectedSlot: "morning",
    selectedLevel: "ALL",
    search: "",
    sundayView: "story",
    sundayLevel: "A1",
    quizAnswers: {},
    deckType: "slot",
    deckIndex: 0,
    deckFlipped: false,
    deckOrder: [],
    learned: loadLearned(),
    deferredPrompt: null,
  };

  function loadLearned() {
    try {
      return new Set(JSON.parse(localStorage.getItem(STORAGE_LEARNED) || "[]"));
    } catch {
      return new Set();
    }
  }

  function saveLearned() {
    localStorage.setItem(STORAGE_LEARNED, JSON.stringify([...state.learned]));
  }

  function wordKey(w) {
    return String(w.de || "").trim().toLowerCase();
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatGermanWord(de) {
    const clean = String(de || "").trim();
    const match = clean.match(/^(der|die|das)\s+(.+)$/i);
    if (!match) return escapeHtml(clean);
    const art = match[1].toLowerCase();
    return `<span class="article-${art}">${escapeHtml(match[1])}</span> ${escapeHtml(match[2])}`;
  }

  function speakGerman(text) {
    if (window.AndroidBridge && typeof window.AndroidBridge.speak === "function") {
      window.AndroidBridge.speak(String(text || ""));
      return;
    }
    if (!("speechSynthesis" in window)) {
      showToast("Speech audio not supported on this browser.");
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "de-DE";
    utter.rate = 0.92;
    const voices = window.speechSynthesis.getVoices();
    const deVoice = voices.find((v) => v.lang && v.lang.toLowerCase().startsWith("de"));
    if (deVoice) utter.voice = deVoice;
    window.speechSynthesis.speak(utter);
  }

  async function fetchJson(path) {
    const sep = path.includes("?") ? "&" : "?";
    const res = await fetch(`${path}${sep}t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  async function fetchDataFile(filename, fallback) {
    if (IS_APK) {
      try {
        return await fetchJson(`${REMOTE_DATA_BASE}/${filename}`);
      } catch {
        // Fallback to bundled APK asset if offline
      }
    }
    try {
      return await fetchJson(`./data/${filename}`);
    } catch {
      return fallback;
    }
  }

  async function loadAllData(showMessage = false) {
    try {
      const [words, stories, meta] = await Promise.all([
        fetchDataFile("words.json", null),
        fetchDataFile("stories.json", { stories: {}, revisions: {} }),
        fetchDataFile("meta.json", {}),
      ]);
      if (!words || !words.days) throw new Error("No vocabulary data");
      state.wordsData = words;
      state.storiesData = stories || { stories: {}, revisions: {} };
      state.meta = meta || {};
      localStorage.setItem(
        STORAGE_CACHE,
        JSON.stringify({ wordsData: state.wordsData, storiesData: state.storiesData, meta: state.meta })
      );
      if (showMessage) showToast("Synced latest vocabulary!");
    } catch {
      try {
        const cached = JSON.parse(localStorage.getItem(STORAGE_CACHE) || "{}");
        if (cached.wordsData) state.wordsData = cached.wordsData;
        if (cached.storiesData) state.storiesData = cached.storiesData;
        if (cached.meta) state.meta = cached.meta;
        if (showMessage) showToast("Offline mode: showing saved words.");
      } catch {
        if (showMessage) showToast("Could not load vocabulary data.");
      }
    }

    if (!IS_APK) {
      try {
        const status = await fetchJson("./api/status");
        if (status && status.ok) {
          state.serverMode = true;
          state.geminiReady = Boolean(status.gemini_configured);
        }
      } catch {
        state.serverMode = false;
      }
    }

    initDefaultsFromUrlAndData();
    renderAll();
  }

  function sortedDates() {
    return Object.keys(state.wordsData.days || {}).sort();
  }

  function initDefaultsFromUrlAndData() {
    const params = new URLSearchParams(window.location.search);
    const dates = sortedDates();
    const urlDate = params.get("date");
    const urlSlot = params.get("slot");
    const urlTab = params.get("tab");
    const urlView = params.get("view");

    if (urlDate && state.wordsData.days[urlDate]) {
      state.selectedDate = urlDate;
    } else if (!state.selectedDate || !state.wordsData.days[state.selectedDate]) {
      state.selectedDate = dates.length ? dates[dates.length - 1] : "";
    }

    const dayWords = state.wordsData.days[state.selectedDate] || [];
    if (urlSlot && SLOTS.includes(urlSlot)) {
      state.selectedSlot = urlSlot;
    } else if (dayWords.length) {
      const available = SLOTS.filter((s) => dayWords.some((w) => w.slot === s));
      if (available.length && !available.includes(state.selectedSlot)) {
        state.selectedSlot = available[available.length - 1];
      }
    }

    if (urlTab && ["today", "practice", "sunday", "automation"].includes(urlTab)) {
      state.tab = urlTab;
    }
    if (urlView && ["story", "revision"].includes(urlView)) {
      state.sundayView = urlView;
    }
  }

  function getDayWords(dateStr = state.selectedDate) {
    return state.wordsData.days[dateStr] || [];
  }

  function getRecentWeekWords() {
    const dates = sortedDates().slice(-6);
    return dates.flatMap((d) => state.wordsData.days[d] || []);
  }

  function getAllWords() {
    return sortedDates().flatMap((d) => state.wordsData.days[d] || []);
  }

  function renderHeader() {
    const total = getAllWords().length;
    const learnedCount = getAllWords().filter((w) => state.learned.has(wordKey(w))).length;
    document.getElementById("headerSubtitle").textContent = `${total} words · ${learnedCount} learned`;
  }

  function renderTodayTab() {
    const dates = sortedDates();
    const dateSelect = document.getElementById("dateSelect");
    dateSelect.innerHTML = dates.length
      ? dates
          .slice()
          .reverse()
          .map((d) => `<option value="${d}" ${d === state.selectedDate ? "selected" : ""}>${d}</option>`)
          .join("")
      : `<option value="">No dates yet</option>`;

    const idx = dates.indexOf(state.selectedDate);
    document.getElementById("prevDateBtn").disabled = idx <= 0;
    document.getElementById("nextDateBtn").disabled = idx < 0 || idx >= dates.length - 1;

    const dayWords = getDayWords();
    document.querySelectorAll("#slotPills .seg-btn").forEach((btn) => {
      const slot = btn.dataset.slot;
      const count = dayWords.filter((w) => w.slot === slot).length;
      btn.textContent = `${SLOT_LABEL[slot]} (${count})`;
      btn.classList.toggle("active", slot === state.selectedSlot);
    });

    document.querySelectorAll("#levelPills .lvl-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.level === state.selectedLevel);
    });

    let list = dayWords.filter((w) => w.slot === state.selectedSlot);
    if (state.selectedLevel !== "ALL") {
      list = list.filter((w) => w.level === state.selectedLevel);
    }
    if (state.search.trim()) {
      const q = state.search.trim().toLowerCase();
      list = list.filter(
        (w) =>
          String(w.de).toLowerCase().includes(q) ||
          String(w.en).toLowerCase().includes(q) ||
          String(w.example).toLowerCase().includes(q)
      );
    }

    const topic = list[0]?.topic || dayWords.find((w) => w.slot === state.selectedSlot)?.topic || "";
    const learnedInSlot = list.filter((w) => state.learned.has(wordKey(w))).length;
    document.getElementById("slotSummary").innerHTML = `
      <span>${topic ? `Topic: <strong>${escapeHtml(topic)}</strong>` : "Daily vocabulary"}</span>
      <span>${learnedInSlot}/${list.length} learned</span>
    `;

    const container = document.getElementById("wordsList");
    if (!list.length) {
      container.innerHTML = `
        <div class="empty-state">
          <p><strong>No words for this slot yet.</strong></p>
          <p class="muted">GitHub Actions automatically adds words at 8:00 AM, 6:00 PM &amp; 10:00 PM IST, or switch slots/dates above.</p>
        </div>
      `;
      return;
    }

    container.innerHTML = list
      .map((w, i) => {
        const key = wordKey(w);
        const isDone = state.learned.has(key);
        const lvl = LEVELS.includes(w.level) ? w.level : "A1";
        return `
          <article class="word-card ${isDone ? "learned" : ""}">
            <div class="word-head">
              <div class="word-title-wrap">
                <div class="badges-row">
                  <span class="lvl-badge lvl-${lvl}">${lvl}</span>
                  ${w.topic ? `<span class="topic-chip">${escapeHtml(w.topic)}</span>` : ""}
                </div>
                <div class="word-de">${formatGermanWord(w.de)}</div>
                <div class="word-en">${escapeHtml(w.en)}</div>
              </div>
              <div class="card-actions">
                <button class="mini-btn" data-speak="${i}" type="button" title="Pronounce" aria-label="Pronounce">🔊</button>
                <button class="mini-btn ${isDone ? "done" : ""}" data-toggle="${i}" type="button" title="Mark learned" aria-label="Mark learned">✓</button>
              </div>
            </div>
            <div class="example-box">
              <div class="example-de">${escapeHtml(w.example)}</div>
              ${w.example_en ? `<div class="example-en">${escapeHtml(w.example_en)}</div>` : ""}
            </div>
          </article>
        `;
      })
      .join("");

    container.querySelectorAll("[data-speak]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const w = list[Number(btn.dataset.speak)];
        speakGerman(`${w.de}. ${w.example}`);
      });
    });

    container.querySelectorAll("[data-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const w = list[Number(btn.dataset.toggle)];
        const key = wordKey(w);
        if (state.learned.has(key)) state.learned.delete(key);
        else state.learned.add(key);
        saveLearned();
        renderHeader();
        renderTodayTab();
        renderStatsTab();
      });
    });
  }

  function buildDeckWords() {
    let base = [];
    if (state.deckType === "slot") base = getDayWords().filter((w) => w.slot === state.selectedSlot);
    else if (state.deckType === "day") base = getDayWords();
    else if (state.deckType === "week") base = getRecentWeekWords();
    else if (state.deckType === "unlearned") base = getAllWords().filter((w) => !state.learned.has(wordKey(w)));
    else base = getAllWords();
    return base;
  }

  function syncDeckOrder(shuffle = false) {
    const words = buildDeckWords();
    state.deckOrder = words.map((_, i) => i);
    if (shuffle) {
      for (let i = state.deckOrder.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [state.deckOrder[i], state.deckOrder[j]] = [state.deckOrder[j], state.deckOrder[i]];
      }
    }
    state.deckIndex = 0;
    state.deckFlipped = false;
  }

  function renderPracticeTab() {
    const words = buildDeckWords();
    if (state.deckOrder.length !== words.length) {
      syncDeckOrder(false);
    }
    const stage = document.getElementById("flashcardStage");
    const counter = document.getElementById("deckCounter");
    const learnedInfo = document.getElementById("deckLearnedInfo");
    const fill = document.getElementById("deckProgressFill");

    if (!words.length) {
      counter.textContent = "0 / 0";
      learnedInfo.textContent = "0 learned";
      fill.style.width = "0%";
      stage.innerHTML = `<div class="empty-state">No words in this deck yet. Pick another deck above!</div>`;
      return;
    }

    if (state.deckIndex >= state.deckOrder.length) state.deckIndex = 0;
    const w = words[state.deckOrder[state.deckIndex]];
    const learnedCount = words.filter((item) => state.learned.has(wordKey(item))).length;
    counter.textContent = `${state.deckIndex + 1} / ${words.length}`;
    learnedInfo.textContent = `${learnedCount} learned`;
    fill.style.width = `${Math.round(((state.deckIndex + 1) / words.length) * 100)}%`;

    const lvl = LEVELS.includes(w.level) ? w.level : "A1";
    stage.innerHTML = `
      <div id="activeFlashcard" class="flashcard">
        <div class="word-head">
          <span class="lvl-badge lvl-${lvl}">${lvl}</span>
          <button id="fcSpeakBtn" class="mini-btn" type="button" title="Pronounce">🔊</button>
        </div>
        <div>
          <div class="flashcard-word">${formatGermanWord(w.de)}</div>
          <div class="example-de">${escapeHtml(w.example)}</div>
          ${
            state.deckFlipped
              ? `<div class="flashcard-answer">
                   <div class="word-en" style="font-size:19px;">${escapeHtml(w.en)}</div>
                   ${w.example_en ? `<div class="example-en" style="margin-top:6px;">${escapeHtml(w.example_en)}</div>` : ""}
                 </div>`
              : `<p class="flashcard-hint" style="margin-top:18px;">Tap card to reveal meaning</p>`
          }
        </div>
        <div class="flashcard-hint">${state.learned.has(wordKey(w)) ? "✓ Already marked learned" : "Tap anywhere to flip"}</div>
      </div>
      <div class="flashcard-controls">
        <button id="fcReviewBtn" class="fc-btn" type="button">↻ Review Again</button>
        <button id="fcGoodBtn" class="fc-btn good" type="button">✓ Got It</button>
      </div>
    `;

    document.getElementById("fcSpeakBtn").addEventListener("click", (e) => {
      e.stopPropagation();
      speakGerman(`${w.de}. ${w.example}`);
    });
    document.getElementById("activeFlashcard").addEventListener("click", () => {
      state.deckFlipped = !state.deckFlipped;
      renderPracticeTab();
    });
    document.getElementById("fcReviewBtn").addEventListener("click", () => {
      state.learned.delete(wordKey(w));
      saveLearned();
      state.deckIndex = (state.deckIndex + 1) % words.length;
      state.deckFlipped = false;
      renderHeader();
      renderPracticeTab();
    });
    document.getElementById("fcGoodBtn").addEventListener("click", () => {
      state.learned.add(wordKey(w));
      saveLearned();
      state.deckIndex = (state.deckIndex + 1) % words.length;
      state.deckFlipped = false;
      renderHeader();
      renderPracticeTab();
      renderStatsTab();
    });
  }

  function renderSundayTab() {
    document.querySelectorAll("#sundayViewSwitch .seg-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === state.sundayView);
    });
    document.querySelectorAll("#sundayLevelPills .lvl-pill").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.slevel === state.sundayLevel);
    });

    const container = document.getElementById("sundayContent");
    const lv = state.sundayLevel;

    if (state.sundayView === "revision") {
      const week = getRecentWeekWords().filter((w) => w.level === lv);
      if (!week.length) {
        container.innerHTML = `<div class="empty-state">No ${lv} words collected this week yet.</div>`;
        return;
      }
      container.innerHTML = `
        <div class="story-card">
          <h3>🔁 Weekly Revision · ${lv} (${week.length} words)</h3>
          <div class="cards-list">
            ${week
              .map(
                (w, idx) => `
              <div class="word-head" style="padding:8px 0; border-bottom:1px solid var(--border);">
                <div>
                  <div style="font-weight:700;">${formatGermanWord(w.de)}</div>
                  <div class="muted">${escapeHtml(w.en)}</div>
                </div>
                <button class="mini-btn" data-rev-speak="${idx}" type="button">🔊</button>
              </div>`
              )
              .join("")}
          </div>
        </div>
      `;
      container.querySelectorAll("[data-rev-speak]").forEach((btn) => {
        btn.addEventListener("click", () => speakGerman(week[Number(btn.dataset.revSpeak)].de));
      });
      return;
    }

    const storyDates = Object.keys(state.storiesData.stories || {}).sort();
    const latestStoryDate = storyDates[storyDates.length - 1];
    const storyItem = latestStoryDate ? state.storiesData.stories[latestStoryDate]?.[lv] : null;

    if (!storyItem) {
      container.innerHTML = `
        <div class="empty-state">
          <p><strong>No Sunday story generated for ${lv} yet.</strong></p>
          <p class="muted">Sunday automation generates a 100-word German story and 3-question quiz for A1–B2. ${
            state.serverMode ? "You can also generate one now in the Setup tab!" : ""
          }</p>
        </div>
      `;
      return;
    }

    const quiz = storyItem.quiz || [];
    container.innerHTML = `
      <div class="story-card">
        <div class="word-head" style="margin-bottom:10px;">
          <div>
            <span class="lvl-badge lvl-${lv}">${lv}</span>
            <span class="topic-chip">${latestStoryDate}</span>
          </div>
          <button id="speakStoryBtn" class="pill-btn" type="button">🔊 Listen</button>
        </div>
        <div class="story-text">${escapeHtml(storyItem.story)}</div>
        <button id="toggleStoryEnBtn" class="pill-btn" style="margin-top:12px;" type="button">Show / Hide English Translation</button>
        <div id="storyEnBox" class="story-en hidden">${escapeHtml(storyItem.english)}</div>
      </div>

      <div class="quiz-card">
        <h3 style="margin:0 0 10px;">📝 ${lv} Comprehension Quiz</h3>
        ${quiz
          .map((q, qi) => {
            const ansKey = `${latestStoryDate}_${lv}_${qi}`;
            const chosen = state.quizAnswers[ansKey];
            return `
              <div class="quiz-q">
                <div><strong>${qi + 1}. ${escapeHtml(q.q)}</strong></div>
                <div class="quiz-options">
                  ${(q.options || [])
                    .map((opt, oi) => {
                      let cls = "quiz-opt";
                      if (chosen !== undefined) {
                        if (oi === Number(q.answer)) cls += " correct";
                        else if (oi === chosen) cls += " wrong";
                      }
                      return `<button class="${cls}" data-qi="${qi}" data-oi="${oi}" type="button">${escapeHtml(opt)}</button>`;
                    })
                    .join("")}
                </div>
              </div>
            `;
          })
          .join("")}
      </div>
    `;

    document.getElementById("speakStoryBtn").addEventListener("click", () => speakGerman(storyItem.story));
    document.getElementById("toggleStoryEnBtn").addEventListener("click", () => {
      document.getElementById("storyEnBox").classList.toggle("hidden");
    });
    container.querySelectorAll(".quiz-opt").forEach((btn) => {
      btn.addEventListener("click", () => {
        const qi = Number(btn.dataset.qi);
        const oi = Number(btn.dataset.oi);
        state.quizAnswers[`${latestStoryDate}_${lv}_${qi}`] = oi;
        renderSundayTab();
      });
    });
  }

  function renderStatsTab() {
    const all = getAllWords();
    const learnedCount = all.filter((w) => state.learned.has(wordKey(w))).length;
    const days = sortedDates().length;
    const storiesCount = Object.keys(state.storiesData.stories || {}).length;

    document.getElementById("statsGrid").innerHTML = `
      <div class="stat-tile"><div class="stat-val">${all.length}</div><div class="stat-lbl">Total Words</div></div>
      <div class="stat-tile"><div class="stat-val">${learnedCount}</div><div class="stat-lbl">Words Learned</div></div>
      <div class="stat-tile"><div class="stat-val">${days}</div><div class="stat-lbl">Active Days</div></div>
      <div class="stat-tile"><div class="stat-val">${storiesCount}</div><div class="stat-lbl">Sunday Stories</div></div>
    `;

    const lastUpdated = state.meta.last_updated || "Unknown";
    const statusText = state.serverMode
      ? `Connected to Local Server (${state.geminiReady ? "Gemini key ready" : "Missing GEMINI_API_KEY in .env"}). Last sync: ${lastUpdated}.`
      : `Cloud Automation Mode (GitHub Actions updates data automatically). Last sync: ${lastUpdated}.`;
    document.getElementById("automationStatusText").textContent = statusText;
    document.getElementById("localGeneratorBox").classList.toggle("hidden", !state.serverMode);
  }

  function switchTab(tabName) {
    state.tab = tabName;
    document.querySelectorAll(".tab-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `tab-${tabName}`);
    });
    document.querySelectorAll(".bottom-nav .nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabName);
    });
  }

  function renderAll() {
    renderHeader();
    switchTab(state.tab);
    renderTodayTab();
    renderPracticeTab();
    renderSundayTab();
    renderStatsTab();
  }

  function bindEvents() {
    document.querySelectorAll(".bottom-nav .nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.getElementById("syncBtn").addEventListener("click", () => loadAllData(true));

    document.getElementById("dateSelect").addEventListener("change", (e) => {
      state.selectedDate = e.target.value;
      renderTodayTab();
      syncDeckOrder(false);
      renderPracticeTab();
    });

    document.getElementById("prevDateBtn").addEventListener("click", () => {
      const dates = sortedDates();
      const idx = dates.indexOf(state.selectedDate);
      if (idx > 0) {
        state.selectedDate = dates[idx - 1];
        renderTodayTab();
      }
    });

    document.getElementById("nextDateBtn").addEventListener("click", () => {
      const dates = sortedDates();
      const idx = dates.indexOf(state.selectedDate);
      if (idx >= 0 && idx < dates.length - 1) {
        state.selectedDate = dates[idx + 1];
        renderTodayTab();
      }
    });

    document.querySelectorAll("#slotPills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedSlot = btn.dataset.slot;
        renderTodayTab();
        syncDeckOrder(false);
        renderPracticeTab();
      });
    });

    document.querySelectorAll("#levelPills .lvl-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedLevel = btn.dataset.level;
        renderTodayTab();
      });
    });

    document.getElementById("searchInput").addEventListener("input", (e) => {
      state.search = e.target.value;
      renderTodayTab();
    });

    document.getElementById("deckSelect").addEventListener("change", (e) => {
      state.deckType = e.target.value;
      syncDeckOrder(false);
      renderPracticeTab();
    });

    document.getElementById("shuffleDeckBtn").addEventListener("click", () => {
      syncDeckOrder(true);
      renderPracticeTab();
      showToast("Deck shuffled");
    });

    document.querySelectorAll("#sundayViewSwitch .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sundayView = btn.dataset.view;
        renderSundayTab();
      });
    });

    document.querySelectorAll("#sundayLevelPills .lvl-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sundayLevel = btn.dataset.slevel;
        renderSundayTab();
      });
    });

    document.querySelectorAll("[data-gen]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const slot = btn.dataset.gen;
        btn.disabled = true;
        showToast(`Generating ${slot}...`);
        try {
          const res = await fetch("./api/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ slot }),
          });
          const data = await res.json();
          if (!res.ok || !data.ok) throw new Error(data.error || "Failed");
          await loadAllData(false);
          if (SLOTS.includes(slot)) {
            state.selectedSlot = slot;
            switchTab("today");
          } else {
            state.sundayView = slot === "sunday_revision" ? "revision" : "story";
            switchTab("sunday");
          }
          renderAll();
          showToast(`Generated ${slot}!`);
        } catch (err) {
          showToast(`Error: ${err.message}`);
        } finally {
          btn.disabled = false;
        }
      });
    });

    const handleInstall = async () => {
      if (!state.deferredPrompt) return;
      state.deferredPrompt.prompt();
      await state.deferredPrompt.userChoice;
      state.deferredPrompt = null;
      document.getElementById("installBtn").classList.add("hidden");
      document.getElementById("installBtnCard").classList.add("hidden");
    };

    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredPrompt = e;
      document.getElementById("installBtn").classList.remove("hidden");
      document.getElementById("installBtnCard").classList.remove("hidden");
    });

    document.getElementById("installBtn").addEventListener("click", handleInstall);
    document.getElementById("installBtnCard").addEventListener("click", handleInstall);
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }

  bindEvents();
  loadAllData(false);
})();
