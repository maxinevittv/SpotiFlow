const state = {
  status: null,
  playlists: [],
  selectedPlaylistIds: new Set(),
  exclusionPresets: [],
  excludedPresets: new Set(),
  availableTags: [],
  clusters: [],
  checkedClusters: new Set(),
  duplicates: null,
  recommendations: [],
  pollTimer: null,
  lastDiscoverSeedArtists: null,
  lastDiscoverSeedTrackIds: [],
};

const $ = (sel) => document.querySelector(sel);

function toast(message, isError = false) {
  const el = document.createElement("div");
  el.className = `toast ${isError ? "error" : ""}`;
  el.textContent = message;
  $("#toast-container").appendChild(el);
  setTimeout(() => el.remove(), 4800);
}

async function api(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `Błąd serwera (${resp.status})`);
  }
  return data;
}

async function init() {
  bindEvents();
  $("#num-clusters-wrap")?.classList.toggle(
    "hidden",
    !["auto", "ai_vibes"].includes($("#analyze-mode")?.value)
  );
  await refreshStatus();
}

function bindEvents() {
  $("#exportify-files")?.addEventListener("change", handleExportifyUpload);
  $("#btn-copy-redirect").addEventListener("click", () => {
    navigator.clipboard.writeText($("#redirect-uri-text").textContent);
    toast("Skopiowano Redirect URI!");
  });

  $("#btn-save-and-connect").addEventListener("click", async () => {
    const clientId = $("#setup-client-id").value.trim();
    if (!clientId) {
      toast("Wklej najpierw Spotify Client ID.", true);
      return;
    }
    try {
      await api("/api/config", {
        method: "POST",
        body: JSON.stringify({ spotify_client_id: clientId }),
      });
      window.location.href = "/api/auth/login";
    } catch (e) {
      toast(e.message, true);
    }
  });

  $("#btn-logout").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    await refreshStatus();
  });

  $("#btn-open-settings").addEventListener("click", () => {
    $("#cfg-redirect-uri").value = state.status?.config?.redirect_uri || "http://127.0.0.1:8888/callback";
    $("#cfg-llm-base-url").value = state.status?.config?.llm_base_url || "";
    $("#cfg-llm-model").value = state.status?.config?.llm_model || "";
    $("#cfg-llm-key").placeholder = state.status?.config?.has_llm_api_key
      ? "Klucz zapisany (zostaw puste, aby nie zmieniać)"
      : "sk-or-... (zostaw puste, aby nie zmieniać)";
    $("#settings-modal").classList.remove("hidden");
  });
  $("#btn-close-settings").addEventListener("click", () => $("#settings-modal").classList.add("hidden"));
  $(".modal-backdrop").addEventListener("click", () => $("#settings-modal").classList.add("hidden"));

  $("#btn-save-settings").addEventListener("click", async () => {
    const payload = {
      redirect_uri: $("#cfg-redirect-uri").value.trim(),
    };
    const cid = $("#cfg-client-id").value.trim();
    const lfm = $("#cfg-lastfm-key").value.trim();
    const llmKey = $("#cfg-llm-key").value.trim();
    const llmUrl = $("#cfg-llm-base-url").value.trim();
    const llmModel = $("#cfg-llm-model").value.trim();
    if (cid) payload.spotify_client_id = cid;
    if (lfm) payload.lastfm_api_key = lfm;
    if (llmKey) payload.llm_api_key = llmKey;
    if (llmUrl) payload.llm_base_url = llmUrl;
    if (llmModel) payload.llm_model = llmModel;

    try {
      await api("/api/config", { method: "POST", body: JSON.stringify(payload) });
      $("#settings-modal").classList.add("hidden");
      toast("Zapisano ustawienia!");
      await refreshStatus();
    } catch (e) {
      toast(e.message, true);
    }
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`#tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  $("#analyze-mode").addEventListener("change", () => {
    const mode = $("#analyze-mode").value;
    $("#num-clusters-wrap").classList.toggle("hidden", mode !== "auto" && mode !== "ai_vibes");
  });

  $("#exclude-keywords")?.addEventListener("input", () => renderExcludeSuggestions());
  $("#btn-sync-playlists").addEventListener("click", syncPlaylists);
  $("#btn-select-big").addEventListener("click", selectBigPlaylists);
  $("#btn-analyze").addEventListener("click", startAnalyze);
  $("#btn-instant-recluster").addEventListener("click", instantRecluster);
  $("#btn-save-selected-clusters").addEventListener("click", saveCheckedClusters);
  $("#btn-toggle-dups").addEventListener("click", () => {
    $("#duplicates-list").classList.toggle("hidden");
  });

  $("#btn-discover")?.addEventListener("click", () => runDiscover(null));
  $("#btn-discover-more")?.addEventListener("click", () =>
    runDiscover(state.lastDiscoverSeedArtists, true)
  );
  $("#btn-toggle-moodmap")?.addEventListener("click", () => {
    const body = $("#mood-map-body");
    body.classList.toggle("hidden");
    $("#btn-toggle-moodmap").textContent = body.classList.contains("hidden") ? "Pokaż" : "Ukryj";
    renderMoodMap();
  });
  $("#btn-clear-feedback")?.addEventListener("click", clearFeedback);
  $("#btn-create-discovery-playlist").addEventListener("click", createDiscoveryPlaylist);
  $("#btn-close-player").addEventListener("click", () => {
    $("#audio-el").pause();
    $("#mini-player").classList.add("hidden");
  });
  $("#btn-generate-names")?.addEventListener("click", () => generateClusterNames(state.clusters));
}

async function handleExportifyUpload(ev) {
  const fileList = Array.from(ev.target.files || []);
  if (fileList.length === 0) return;

  const statusEl = $("#exportify-status");
  if (statusEl) {
    statusEl.classList.remove("hidden");
    statusEl.textContent = "⏳ Wczytuję pliki z Exportify...";
  }

  try {
    const files = await Promise.all(
      fileList.map(async (f) => ({ filename: f.name, content: await f.text() }))
    );
    const res = await api("/api/import/exportify", {
      method: "POST",
      body: JSON.stringify({ files }),
    });
    const msg = `✅ Wczytano ${res.imported} utworów z Exportify (${res.with_genres} z gatunkami, ${res.with_mood} z nastrojem, ${res.with_bpm} z BPM${res.with_audio ? `, ${res.with_audio} z pełnymi danymi audio` : ""}). Dziury bez gatunków (${res.missing_genres}) uzupełni nasz system przy Analizie.`;
    if (statusEl) statusEl.textContent = msg;
    toast(`Zaimportowano ${res.imported} utworów z Exportify!`);
    await refreshAvailableTags();
  } catch (e) {
    if (statusEl) statusEl.textContent = `❌ ${e.message}`;
    toast(e.message, true);
  } finally {
    ev.target.value = "";
  }
}

async function refreshStatus() {
  const status = await api("/api/status");
  state.status = status;
  state.exclusionPresets = status.exclusion_presets || [];
  setFeedbackCount(status.feedback_count || 0);
  $("#redirect-uri-text").textContent = status.config.redirect_uri;

  const connected = status.auth.connected;
  $("#setup-card").classList.toggle("hidden", connected);
  $("#workspace").classList.toggle("hidden", !connected);
  $("#user-badge").classList.toggle("hidden", !connected);

  if (connected) {
    $("#user-name").textContent = status.auth.display_name || "Połączono";
    const planEl = $("#user-plan");
    const isPremium = (status.auth.product || "").toLowerCase() === "premium";
    planEl.textContent = status.auth.product || "Spotify";
    planEl.classList.toggle("warn", !isPremium);

    renderExclusionPresets();
    await loadPlaylists();
    if (state.playlists.length === 0) {
      await syncPlaylists();
    }
  }
}

function renderExclusionPresets() {
  const container = $("#exclude-presets");
  if (!container) return;
  container.innerHTML = "";

  for (const p of state.exclusionPresets) {
    const active = state.excludedPresets.has(p.key);
    const label = document.createElement("label");
    label.className = `exclude-chip ${active ? "active" : ""}`;
    label.innerHTML = `
      <input type="checkbox" value="${escapeHtml(p.key)}" ${active ? "checked" : ""} />
      <span>${escapeHtml(p.label)}</span>
    `;
    const cb = label.querySelector("input");
    cb.addEventListener("change", () => {
      if (cb.checked) {
        state.excludedPresets.add(p.key);
      } else {
        state.excludedPresets.delete(p.key);
      }
      label.classList.toggle("active", cb.checked);
    });
    container.appendChild(label);
  }
}

function getExclusionPayload() {
  const exclude_presets = Array.from(state.excludedPresets);
  const rawKeywords = $("#exclude-keywords")?.value || "";
  const exclude_keywords = rawKeywords
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  return { exclude_presets, exclude_keywords };
}

function getGroupingOptions() {
  const maxTracksVal = $("#opt-max-tracks")?.value?.trim();
  const maxMinutesVal = $("#opt-max-minutes")?.value?.trim();
  const minTracksVal = $("#opt-min-tracks")?.value?.trim();
  return {
    allow_overlap: Boolean($("#opt-allow-overlap")?.checked),
    min_cluster_size: minTracksVal ? Number(minTracksVal) : 30,
    max_tracks: maxTracksVal ? Number(maxTracksVal) : null,
    max_duration_minutes: maxMinutesVal ? Number(maxMinutesVal) : null,
    limit_mode: $("#opt-limit-mode")?.value || "split",
  };
}

async function refreshAvailableTags() {
  const playlistIds = Array.from(state.selectedPlaylistIds);
  if (playlistIds.length === 0) {
    state.availableTags = [];
    renderExcludeSuggestions();
    return;
  }
  try {
    const res = await api("/api/tags", {
      method: "POST",
      body: JSON.stringify({ playlist_ids: playlistIds }),
    });
    state.availableTags = res.tags || [];
    renderExcludeSuggestions();
  } catch {
    // brak cache przed pierwszą analizą
  }
}

function toggleCustomKeyword(tag, replaceLastPartial = false) {
  const input = $("#exclude-keywords");
  if (!input) return;
  const rawParts = input.value.split(",");
  const lastRaw = (rawParts[rawParts.length - 1] || "").trim().toLowerCase();

  let list = rawParts.map((s) => s.trim().toLowerCase()).filter(Boolean);
  if (replaceLastPartial && lastRaw && tag.includes(lastRaw) && lastRaw !== tag) {
    list[list.length - 1] = tag;
    list = Array.from(new Set(list));
  } else if (list.includes(tag)) {
    list = list.filter((x) => x !== tag);
  } else {
    list.push(tag);
  }
  input.value = list.join(", ");
  renderExcludeSuggestions();
}

function renderExcludeSuggestions() {
  const wrap = $("#exclude-suggestions-wrap");
  const box = $("#exclude-suggestions");
  if (!wrap || !box) return;

  if (!state.availableTags || state.availableTags.length === 0) {
    wrap.classList.add("hidden");
    return;
  }
  wrap.classList.remove("hidden");

  const rawValue = $("#exclude-keywords")?.value || "";
  const parts = rawValue.split(",");
  const activeSet = new Set(parts.map((s) => s.trim().toLowerCase()).filter(Boolean));
  const lastFragment = (parts[parts.length - 1] || "").trim().toLowerCase();
  const isTypingFragment = lastFragment.length >= 2 && !state.availableTags.some((t) => t.tag === lastFragment);

  const visibleTags = isTypingFragment
    ? state.availableTags.filter((item) => item.tag.includes(lastFragment) || activeSet.has(item.tag))
    : state.availableTags;

  box.innerHTML = "";
  for (const item of visibleTags.slice(0, 36)) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `tag-suggestion-chip ${activeSet.has(item.tag) ? "active" : ""}`;
    btn.textContent = `${item.tag} (${item.count})`;
    btn.addEventListener("click", () => toggleCustomKeyword(item.tag, isTypingFragment));
    box.appendChild(btn);
  }
}

async function loadPlaylists() {
  const data = await api("/api/playlists");
  state.playlists = data.playlists || [];
  renderPlaylists();
  renderTargetPlaylistSelect();
}

async function syncPlaylists() {
  try {
    toast("Pobieram Twoje playlisty ze Spotify...");
    const data = await api("/api/playlists/sync", { method: "POST" });
    state.playlists = data.playlists || [];
    renderPlaylists();
    renderTargetPlaylistSelect();
    toast(`Zsynchronizowano ${state.playlists.length} playlist!`);
  } catch (e) {
    toast(e.message, true);
  }
}

function renderPlaylists() {
  const grid = $("#playlists-grid");
  grid.innerHTML = "";
  for (const p of state.playlists) {
    const editable = Boolean(p.is_owned || p.is_collaborative);
    const tile = document.createElement("div");
    tile.className = `playlist-tile ${state.selectedPlaylistIds.has(p.id) ? "selected" : ""} ${!editable ? "disabled" : ""}`;
    if (!editable) {
      tile.title = "Spotify API od 2026 r. udostępnia utwory tylko z playlist, których jesteś właścicielem lub współtwórcą.";
    }

    const coverHtml = p.image_url
      ? `<img class="playlist-cover" src="${p.image_url}" alt="" />`
      : `<div class="playlist-cover">${p.id === "__liked_songs__" ? "❤️" : "🎵"}</div>`;

    tile.innerHTML = `
      ${coverHtml}
      <div class="playlist-meta">
        <div class="playlist-name">${escapeHtml(p.name)}</div>
        <div class="playlist-sub">
          ${p.track_count} utworów ${p.cached_count ? `• w pamięci: ${p.cached_count}` : ""}
          ${!editable ? "• tylko odczyt (cudza)" : ""}
        </div>
      </div>
    `;

    if (editable) {
      tile.addEventListener("click", () => {
        if (state.selectedPlaylistIds.has(p.id)) {
          state.selectedPlaylistIds.delete(p.id);
        } else {
          state.selectedPlaylistIds.add(p.id);
        }
        renderPlaylists();
      });
    }
    grid.appendChild(tile);
  }
  updateSelectedTotal();
}

function renderTargetPlaylistSelect() {
  const sel = $("#discover-target-playlist");
  sel.innerHTML = "";
  for (const p of state.playlists) {
    if ((p.is_owned || p.is_collaborative) && p.id !== "__liked_songs__") {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = `${p.name} (${p.track_count})`;
      sel.appendChild(opt);
    }
  }
}

function selectBigPlaylists() {
  state.selectedPlaylistIds.clear();
  for (const p of state.playlists) {
    if ((p.is_owned || p.is_collaborative) && p.id !== "__liked_songs__" && p.track_count >= 100) {
      state.selectedPlaylistIds.add(p.id);
    }
  }
  if (state.selectedPlaylistIds.size === 0) {
    for (const p of state.playlists) {
      if (p.is_owned || p.is_collaborative) {
        state.selectedPlaylistIds.add(p.id);
      }
    }
  }
  renderPlaylists();
}

function updateSelectedTotal() {
  let total = 0;
  for (const p of state.playlists) {
    if (state.selectedPlaylistIds.has(p.id)) total += p.track_count || 0;
  }
  $("#selected-tracks-total").textContent = total;
  $("#btn-analyze").disabled = state.selectedPlaylistIds.size === 0;
  refreshAvailableTags();
}

async function startAnalyze() {
  const playlistIds = Array.from(state.selectedPlaylistIds);
  if (playlistIds.length === 0) return;

  $("#progress-box").classList.remove("hidden");
  $("#btn-analyze").disabled = true;

  try {
    const res = await api("/api/analyze", {
      method: "POST",
      body: JSON.stringify({
        playlist_ids: playlistIds,
        mode: $("#analyze-mode").value,
        num_clusters: Number($("#num-clusters").value || 8),
        force_refresh: $("#opt-force-refresh").checked,
        enrich_bpm: $("#opt-enrich-bpm").checked,
        ...getExclusionPayload(),
        ...getGroupingOptions(),
      }),
    });
    pollJob(res.job_id);
  } catch (e) {
    toast(e.message, true);
    $("#btn-analyze").disabled = false;
  }
}

function pollJob(jobId) {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      const pct = job.total > 0 ? Math.min(100, Math.round((job.current / job.total) * 100)) : 0;
      $("#progress-message").textContent = job.message || "Przetwarzanie...";
      $("#progress-percent").textContent = `${pct}%`;
      $("#progress-fill").style.width = `${pct}%`;

      if (job.done) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        $("#btn-analyze").disabled = false;
        if (job.error) {
          toast(job.error, true);
          return;
        }
        applyClusterResult(job.result);
        await loadPlaylists();
        toast("Analiza zakończona!");
        const ms = job.result?.mood_stats;
        if (ms?.error) {
          toast(`Ocena nastroju: ${ms.error}`, true);
        } else if (ms && ms.requested > 0) {
          toast(`Oceniono nastrój ${ms.labeled} utworów${ms.unknown ? ` (${ms.unknown} nieznanych modelowi)` : ""}.`);
        }
      }
    } catch (e) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      $("#btn-analyze").disabled = false;
      toast(e.message, true);
    }
  }, 600);
}

async function instantRecluster() {
  const playlistIds = Array.from(state.selectedPlaylistIds);
  if (playlistIds.length === 0) return;
  try {
    const res = await api("/api/recluster", {
      method: "POST",
      body: JSON.stringify({
        playlist_ids: playlistIds,
        mode: $("#analyze-mode").value,
        num_clusters: Number($("#num-clusters").value || 8),
        ...getExclusionPayload(),
        ...getGroupingOptions(),
      }),
    });
    applyClusterResult(res);
    toast("Przeliczono podział tematyczny!");
  } catch (e) {
    toast(e.message, true);
  }
}

function _clusterToNamePayload(c) {
  const tracks = c.tracks || [];
  const vals = tracks.map((t) => t.valence).filter((v) => v !== null && v !== undefined);
  const ens = tracks.map((t) => t.energy).filter((e) => e !== null && e !== undefined);
  const avg = (arr) => (arr.length ? Number((arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(2)) : null);

  return {
    cluster_id: c.cluster_id,
    title: c.title || "",
    description: c.description || "",
    track_count: tracks.length,
    top_tags: c.top_tags || [],
    sample_artists: c.sample_artists || [],
    sample_tracks: tracks.slice(0, 6).map((t) => `${t.name} — ${t.primary_artist}`),
    bpm_avg: c.bpm_avg || null,
    year_range: c.year_min ? `${c.year_min}–${c.year_max || c.year_min}` : "",
    avg_valence: avg(vals),
    avg_energy: avg(ens),
    popularity_avg: c.popularity_avg ?? null,
    danceability_avg: c.danceability_avg ?? null,
    acousticness_avg: c.acousticness_avg ?? null,
  };
}

async function generateClusterNames(targetClusters) {
  if (!targetClusters || targetClusters.length === 0) return;
  const btnAll = $("#btn-generate-names");
  const origText = btnAll?.textContent;
  if (btnAll) {
    btnAll.disabled = true;
    btnAll.textContent = "⏳ Wymyślam nazwy...";
  }

  try {
    const avoid_names = state.clusters.map((c) => c.title).filter(Boolean);
    const res = await api("/api/clusters/name", {
      method: "POST",
      body: JSON.stringify({
        clusters: targetClusters.map(_clusterToNamePayload),
        avoid_names,
      }),
    });
    const names = res.names || {};
    let updated = 0;
    for (const c of state.clusters) {
      if (names[c.cluster_id]) {
        c.title = names[c.cluster_id];
        updated += 1;
      }
    }
    renderClusters();
    toast(
      res.used_llm
        ? `Wymyślono ${updated} nowych nazw w Twoim stylu!`
        : "Brak klucza OpenRouter/Anthropic w Ustawieniach — zostawiono domyślne nazwy."
    );
  } catch (e) {
    toast(e.message, true);
  } finally {
    if (btnAll) {
      btnAll.disabled = false;
      btnAll.textContent = origText;
    }
  }
}

function applyClusterResult(result) {
  if (result.ai_note) toast(result.ai_note, true);
  state.clusters = result.clusters || [];
  state.duplicates = result.duplicates || null;
  state.checkedClusters = new Set(state.clusters.map((c) => c.cluster_id));

  if (Array.isArray(result.available_tags)) {
    state.availableTags = result.available_tags;
    renderExcludeSuggestions();
  }

  $("#results-section").classList.remove("hidden");
  $("#stat-unique").textContent = result.filtered_tracks_count ?? result.total_unique_tracks ?? 0;
  $("#stat-clusters").textContent = state.clusters.length;
  const dupCount = state.duplicates?.exact_duplicate_instances || 0;
  $("#stat-dups").textContent = dupCount;
  if ($("#stat-excluded")) {
    $("#stat-excluded").textContent = result.excluded_count || 0;
  }

  if ((result.skipped_small_count || 0) > 0) {
    toast(`Pominięto ${result.skipped_small_count} pojedynczych utworów poniżej minimum (${$("#opt-min-tracks")?.value || 30}).`);
  }

  const dupPanel = $("#duplicates-panel");
  if (dupCount > 0 || (state.duplicates?.near_duplicates?.length || 0) > 0) {
    dupPanel.classList.remove("hidden");
    const exactHtml = (state.duplicates.exact_duplicates || [])
      .map((d) => `<div>• <strong>${escapeHtml(d.name)}</strong> — ${escapeHtml(d.primary_artist)} (×${d.count})</div>`)
      .join("");
    const nearHtml = (state.duplicates.near_duplicates || [])
      .map((d) => `<div>• <em>${escapeHtml(d.name)}</em> — ${escapeHtml(d.primary_artist)} (warianty: ${escapeHtml(d.variants.join(", "))})</div>`)
      .join("");
    $("#duplicates-list").innerHTML = exactHtml + nearHtml;
  } else {
    dupPanel.classList.add("hidden");
  }

  renderClusters();
}

function formatDuration(ms) {
  if (!ms) return "";
  const totalMin = Math.round(ms / 60000);
  if (totalMin < 60) return `~${totalMin} min`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return m > 0 ? `~${h} godz. ${m} min` : `~${h} godz.`;
}

function renderClusters() {
  const grid = $("#clusters-grid");
  grid.innerHTML = "";
  $("#checked-clusters-count").textContent = state.checkedClusters.size;

  for (const c of state.clusters) {
    const card = document.createElement("article");
    card.className = "cluster-card";

    const checked = state.checkedClusters.has(c.cluster_id) ? "checked" : "";
    const durText = formatDuration(c.total_duration_ms);
    const bpmText = c.bpm_avg ? `~${c.bpm_avg} BPM (${c.bpm_min}-${c.bpm_max})` : "";
    const yearText = c.year_min ? `${c.year_min}–${c.year_max}` : "";
    const tagsHtml = [
      ...(c.top_tags || []).map((t) => `<span class="tag">#${escapeHtml(t)}</span>`),
      bpmText ? `<span class="tag">${bpmText}</span>` : "",
      yearText ? `<span class="tag">${yearText}</span>` : "",
    ].join("");

    card.innerHTML = `
      <div class="cluster-top">
        <input type="checkbox" class="cluster-check" ${checked} />
        <input type="text" class="cluster-title-input" value="${escapeHtml(c.title)}" />
        <button class="btn btn-ghost btn-sm btn-roll-name" title="Wylosuj inną nazwę dla tej playlisty">🎲</button>
        <span class="pill">${c.tracks.length} utw.${durText ? ` • ${durText}` : ""}</span>
      </div>
      <div class="muted">${escapeHtml(c.description || "")}</div>
      <div class="tag-row">${tagsHtml}</div>
      <div class="muted"><strong>Artyści:</strong> ${escapeHtml((c.sample_artists || []).join(", "))}</div>
      <div class="btn-group">
        <button class="btn btn-secondary btn-sm btn-toggle-tracks">👁️ Podgląd utworów</button>
        <button class="btn btn-secondary btn-sm btn-cluster-discover">✨ Odkryj podobne</button>
        <button class="btn btn-secondary btn-sm btn-export-csv">📥 CSV</button>
        <button class="btn btn-primary btn-sm btn-save-one">💾 Zapisz na Spotify</button>
      </div>
      <div class="cluster-tracks hidden"></div>
    `;

    card.querySelector(".cluster-check").addEventListener("change", (ev) => {
      if (ev.target.checked) state.checkedClusters.add(c.cluster_id);
      else state.checkedClusters.delete(c.cluster_id);
      $("#checked-clusters-count").textContent = state.checkedClusters.size;
    });

    card.querySelector(".cluster-title-input").addEventListener("input", (ev) => {
      c.title = ev.target.value;
    });
    card.querySelector(".btn-roll-name")?.addEventListener("click", () => generateClusterNames([c]));

    const tracksBox = card.querySelector(".cluster-tracks");
    card.querySelector(".btn-toggle-tracks").addEventListener("click", () => {
      const opening = tracksBox.classList.contains("hidden");
      tracksBox.classList.toggle("hidden");
      if (opening && tracksBox.children.length === 0) {
        renderClusterTracks(c, tracksBox);
      }
    });

    card.querySelector(".btn-cluster-discover").addEventListener("click", () => {
      document.querySelector('[data-tab="discover"]').click();
      runDiscover(c.sample_artists || [], false, c.tracks.slice(0, 300).map((t) => t.id));
    });

    card.querySelector(".btn-export-csv").addEventListener("click", () => {
      downloadClusterCsv(c);
    });

    card.querySelector(".btn-save-one").addEventListener("click", async () => {
      await saveClustersToSpotify([c]);
    });

    grid.appendChild(card);
  }
  renderMoodMap();
}

function renderClusterTracks(cluster, container) {
  container.innerHTML = "";
  const shown = cluster.tracks.slice(0, 120);
  for (const t of shown) {
    const row = document.createElement("div");
    row.className = "track-row";
    row.innerHTML = `
      <img src="${t.image_url || ""}" alt="" />
      <div class="track-info">
        <div class="track-name">${escapeHtml(t.name)}</div>
        <div class="track-artist">${moodBadgeHtml(t)}${escapeHtml(t.primary_artist)}${t.release_year ? ` • ${t.release_year}` : ""}${t.bpm ? ` • ${t.bpm} BPM` : ""}</div>
      </div>
      <button class="btn btn-ghost btn-sm btn-preview" title="Odsłuchaj 30s">▶</button>
      <select class="move-select" title="Przenieś do innej grupy">
        <option value="">Przenieś...</option>
        ${state.clusters
          .filter((other) => other.cluster_id !== cluster.cluster_id)
          .map((other) => `<option value="${other.cluster_id}">${escapeHtml(other.title.slice(0, 28))}</option>`)
          .join("")}
      </select>
      ${cluster.bucket_key ? `<button class="btn btn-ghost btn-sm btn-ban" title="Nie pasuje do tej grupy — zapamiętaj i nie wstawiaj tu ponownie">🚫</button>` : ""}
      <button class="btn btn-ghost btn-sm btn-remove" title="Usuń z grupy">✕</button>
    `;

    row.querySelector(".btn-preview").addEventListener("click", () => playPreview(t));
    row.querySelector(".btn-ban")?.addEventListener("click", () => banTrack(cluster, t));
    row.querySelector(".move-select").addEventListener("change", (ev) => {
      const targetId = ev.target.value;
      if (!targetId) return;
      const targetCluster = state.clusters.find((x) => x.cluster_id === targetId);
      if (!targetCluster) return;
      cluster.tracks = cluster.tracks.filter((x) => x.id !== t.id);
      targetCluster.tracks.unshift(t);
      renderClusters();
      toast(`Przeniesiono „${t.name}” do „${targetCluster.title}”.`);
    });
    row.querySelector(".btn-remove").addEventListener("click", () => {
      cluster.tracks = cluster.tracks.filter((x) => x.id !== t.id);
      renderClusters();
    });
    container.appendChild(row);
  }
  if (cluster.tracks.length > shown.length) {
    const note = document.createElement("div");
    note.className = "muted";
    note.textContent = `Pokazano ${shown.length} z ${cluster.tracks.length} utworów (wszystkie zostaną zapisane na Spotify).`;
    container.appendChild(note);
  }
}

async function saveCheckedClusters() {
  const selected = state.clusters.filter(
    (c) => state.checkedClusters.has(c.cluster_id) && c.tracks.length > 0
  );
  if (selected.length === 0) {
    toast("Zaznacz przynajmniej jedną grupę z utworami.", true);
    return;
  }
  await saveClustersToSpotify(selected);
}

async function saveClustersToSpotify(clusters) {
  const isPublic = $("#opt-public-playlists").checked;
  const payload = {
    playlists: clusters.map((c) => ({
      name: c.title || "SpotiFlow Playlist",
      description: `${c.description || "Posegregowano w SpotiFlow"} (${c.tracks.length} utworów)`,
      track_uris: c.tracks.map((t) => t.uri),
      public: isPublic,
    })),
  };

  try {
    toast(`Tworzę ${clusters.length} playlist(y) na Twoim Spotify...`);
    const res = await api("/api/playlists/create", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    toast(`Zapisano ${res.created.length} playlist(y) na Spotify!`);
    await loadPlaylists();
  } catch (e) {
    toast(e.message, true);
  }
}

async function runDiscover(seedArtists = null, append = false, seedTrackIds = null) {
  const source = $("#discover-source").value;
  const playlistIds = source === "selected" ? Array.from(state.selectedPlaylistIds) : [];

  if (!append) {
    state.lastDiscoverSeedArtists = seedArtists;
    state.lastDiscoverSeedTrackIds = seedTrackIds || [];
    state.recommendations = [];
    $("#discover-grid").innerHTML = "";
    $("#discover-more-wrap")?.classList.add("hidden");
    $("#discover-loading").classList.remove("hidden");
  } else {
    const moreBtn = $("#btn-discover-more");
    if (moreBtn) {
      moreBtn.disabled = true;
      moreBtn.textContent = "⏳ Szukam kolejnych 24 utworów...";
    }
  }

  const exclude_items = append
    ? state.recommendations.map((r) => ({
        id: r.id || "",
        artist: r.primary_artist || "",
        name: r.name || "",
      }))
    : [];

  try {
    const res = await api("/api/discover", {
      method: "POST",
      body: JSON.stringify({
        playlist_ids: playlistIds,
        seed_artists: seedArtists || [],
        seed_track_ids: state.lastDiscoverSeedTrackIds || [],
        limit: 24,
        exclude_items,
        ...getExclusionPayload(),
      }),
    });
    const fresh = res.recommendations || [];
    if (append) {
      const existingIds = new Set(state.recommendations.map((r) => r.id));
      const uniqueFresh = fresh.filter((r) => !existingIds.has(r.id));
      state.recommendations = [...state.recommendations, ...uniqueFresh];
      if (uniqueFresh.length === 0) {
        toast("Nie znaleziono już kolejnych nowych utworów dla tego źródła.", true);
      } else {
        toast(`Dołożono ${uniqueFresh.length} nowych utworów (razem ${state.recommendations.length})!`);
      }
    } else {
      state.recommendations = fresh;
    }
    renderRecommendations();
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("#discover-loading").classList.add("hidden");
    const moreBtn = $("#btn-discover-more");
    if (moreBtn) {
      moreBtn.disabled = false;
      moreBtn.textContent = "➕ Dołóż kolejne 24 inne utwory";
    }
  }
}

function renderRecommendations() {
  const grid = $("#discover-grid");
  grid.innerHTML = "";
  const hasRecs = state.recommendations.length > 0;
  $("#discover-toolbar").classList.toggle("hidden", !hasRecs);
  $("#discover-more-wrap")?.classList.toggle("hidden", !hasRecs);

  const createBtn = $("#btn-create-discovery-playlist");
  if (createBtn) {
    createBtn.textContent = `💾 Utwórz nową playlistę „Odkrycia SpotiFlow” (${state.recommendations.length} utw.)`;
  }

  if (!hasRecs) {
    grid.innerHTML = `<p class="muted">Nie znaleziono propozycji — upewnij się, że zaznaczyłeś playlisty lub masz historię słuchania na Spotify.</p>`;
    return;
  }

  for (const r of state.recommendations) {
    const card = document.createElement("div");
    card.className = "discover-card";
    card.innerHTML = `
      <img src="${r.image_url || ""}" alt="" />
      <div class="discover-body">
        <div class="track-name">${escapeHtml(r.name)}</div>
        <div class="track-artist">${recMoodBadgeHtml(r)}${escapeHtml(r.primary_artist)}</div>
        <div class="muted" style="font-size:0.76rem;">${escapeHtml(r.seed_reason || "")}</div>
        <div class="discover-actions">
          <button class="btn btn-secondary btn-sm btn-rec-preview" ${!r.preview_url ? "disabled" : ""}>▶ 30s</button>
          <button class="btn btn-primary btn-sm btn-rec-add">+ Do playlisty</button>
          ${r.spotify_url ? `<a class="btn btn-ghost btn-sm" href="${r.spotify_url}" target="_blank" rel="noopener">Spotify ↗</a>` : ""}
        </div>
      </div>
    `;

    card.querySelector(".btn-rec-preview").addEventListener("click", () => playPreview(r));
    card.querySelector(".btn-rec-add").addEventListener("click", async () => {
      const targetId = $("#discover-target-playlist").value;
      if (!targetId) {
        toast("Brak wybranej docelowej playlisty.", true);
        return;
      }
      try {
        await api(`/api/playlists/${targetId}/add`, {
          method: "POST",
          body: JSON.stringify({ track_uris: [r.uri] }),
        });
        toast(`Dodano „${r.name}” do wybranej playlisty!`);
      } catch (e) {
        toast(e.message, true);
      }
    });

    grid.appendChild(card);
  }
}

async function createDiscoveryPlaylist() {
  if (state.recommendations.length === 0) return;
  try {
    const res = await api("/api/playlists/create", {
      method: "POST",
      body: JSON.stringify({
        playlists: [
          {
            name: `✨ Odkrycia SpotiFlow (${new Date().toLocaleDateString("pl-PL")})`,
            description: "Świeże utwory w Twoim klimacie wygenerowane przez SpotiFlow",
            track_uris: state.recommendations.map((r) => r.uri),
            public: false,
          },
        ],
      }),
    });
    toast(`Utworzono playlistę „${res.created[0].name}”!`);
    await loadPlaylists();
  } catch (e) {
    toast(e.message, true);
  }
}

async function playPreview(track) {
  let url = track.preview_url;
  if (!url && track.id) {
    try {
      const res = await api(`/api/tracks/${track.id}/preview`);
      url = res.preview_url;
      track.preview_url = url;
    } catch {
      url = null;
    }
  }
  if (!url) {
    toast("Brak 30-sekundowego podglądu audio dla tego utworu.", true);
    return;
  }
  $("#player-cover").src = track.image_url || "";
  $("#player-title").textContent = track.name;
  $("#player-artist").textContent = track.primary_artist || "";
  const audio = $("#audio-el");
  audio.src = url;
  $("#mini-player").classList.remove("hidden");
  audio.play().catch(() => {});
}

// --- Nastrój utworu: emoji + podpowiedź „dlaczego tu?" ------------------------------------------

function moodEmoji(valence) {
  if (valence === null || valence === undefined) return "";
  if (valence < 0.35) return "😢";
  if (valence < 0.5) return "😕";
  if (valence < 0.65) return "😐";
  return "😊";
}

function moodTitle(t) {
  const hasV = t.valence !== null && t.valence !== undefined;
  const hasE = t.energy !== null && t.energy !== undefined;
  if (!hasV && !hasE) return "";
  const parts = [];
  if (hasV) parts.push(`nastrój: ${t.valence.toFixed(2)} (0 = smutny, 1 = radosny)`);
  if (hasE) parts.push(`energia: ${t.energy.toFixed(2)}`);
  parts.push(
    {
      llm: "ocena modelu (temat i ton utworu)",
      audio: "dane audio ze Spotify (Exportify)",
      "llm+audio": "ocena modelu + dane audio ze Spotify",
    }[t.mood_source] || "szacunek z tagów, tytułu i tempa"
  );
  if ((t.mood_tags || []).length) parts.push(t.mood_tags.map((x) => `#${x}`).join(" "));
  return parts.join(" · ");
}

function moodBadgeHtml(t) {
  const title = moodTitle(t);
  if (!title) return "";
  const icon = moodEmoji(t.valence) || "🎚️";
  return `<span class="track-mood" title="${escapeHtml(title)}">${icon}</span>`;
}

function recMoodBadgeHtml(r) {
  if (!r.mood) return "";
  return moodBadgeHtml({ ...r.mood, mood_source: r.mood.source, mood_tags: [] });
}

// --- Ręczne poprawki „ten utwór nie pasuje tutaj" -------------------------------------------------

function setFeedbackCount(n) {
  const count = $("#feedback-count");
  if (count) count.textContent = n;
  $("#feedback-box")?.classList.toggle("hidden", !n);
}

async function banTrack(cluster, track) {
  try {
    const res = await api("/api/feedback/ban", {
      method: "POST",
      body: JSON.stringify({ track_id: track.id, bucket_key: cluster.bucket_key }),
    });
    cluster.tracks = cluster.tracks.filter((x) => x.id !== track.id);
    setFeedbackCount(res.feedback_count);
    renderClusters();
    toast(`Zapamiętano: „${track.name}” nie pasuje do „${cluster.title}”. Przy kolejnym przeliczeniu trafi gdzie indziej.`);
  } catch (e) {
    toast(e.message, true);
  }
}

async function clearFeedback() {
  if (!window.confirm("Wyczyścić wszystkie zapamiętane poprawki ręczne?")) return;
  try {
    await api("/api/feedback/clear", { method: "POST" });
    setFeedbackCount(0);
    toast("Wyczyszczono zapamiętane poprawki. Kliknij „Przelicz układ natychmiast”, żeby je zastosować.");
  } catch (e) {
    toast(e.message, true);
  }
}

// --- Mapa nastrojów: smutny ↔ pogodny (oś X) i spokojny ↔ intensywny (oś Y) ------------------------

function clusterColor(index, total) {
  return `hsl(${Math.round((index * 360) / Math.max(total, 1))}, 70%, 60%)`;
}

// Rozsunięcie punktów o tym samym wyniku. Oceny modelu i heurystyk są zaokrąglone (np. co 0,05–0,1),
// przez co punkty ustawiałyby się w siatkę — dlatego rozmywamy je tym mocniej, im mniej dokładne jest
// źródło oceny. Dane audio ze Spotify są ciągłe i prawie nie wymagają rozsunięcia.
const JITTER_BY_SOURCE = { audio: 0.006, "llm+audio": 0.03, llm: 0.07, heuristic: 0.07 };
function jitter(id, axis, source) {
  let h = axis === "x" ? 0x811c9dc5 : 0x9e3779b9;
  const str = `${axis}:${id}`;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  h = Math.imul(h ^ (h >>> 15), 0x2c1b3c6d);
  h = Math.imul(h ^ (h >>> 12), 0x297a2d39);
  h ^= h >>> 15;
  const u1 = (h >>> 0) / 0xffffffff;
  const u2 = (Math.imul(h, 0x9e3779b1) >>> 0) / 0xffffffff;
  const amp = JITTER_BY_SOURCE[source] ?? 0.07;
  return (u1 + u2 - 1) * amp; // rozkład trójkątny: gęściej przy środku, bez ostrych krawędzi
}

function renderMoodMap() {
  const panel = $("#mood-map-panel");
  if (!panel) return;
  const all = state.clusters.flatMap((c, ci) => c.tracks.map((t) => ({ t, c, ci })));
  panel.classList.toggle("hidden", all.length === 0);
  if (all.length === 0) return;

  const rated = all.filter(({ t }) => t.valence != null && t.energy != null);
  let note = `${rated.length} z ${all.length} utworów ma ocenę nastroju i energii. Kliknij playlistę w legendzie, żeby ją podświetlić.`;
  if (rated.length < all.length * 0.3) {
    note += " Dodaj klucz API modelu językowego w Ustawieniach, żeby ocenić resztę.";
  }
  $("#mood-map-note").textContent = note;

  const body = $("#mood-map-body");
  if (body.classList.contains("hidden")) return;

  const activeCi = state.activeMoodCluster ?? null;
  const W = 680, H = 410, PAD = 44;
  const iw = W - 2 * PAD, ih = H - 2 * PAD;
  const clamp01 = (v) => Math.min(1, Math.max(0, v));
  const px = (v) => PAD + clamp01(v) * iw;
  const py = (e) => H - PAD - clamp01(e) * ih;

  // Zawsze rysujemy wybraną playlistę na końcu (na wierzchu)
  const sortedRated = activeCi === null
    ? rated
    : [
        ...rated.filter((item) => item.ci !== activeCi),
        ...rated.filter((item) => item.ci === activeCi),
      ];

  const dots = sortedRated
    .map(({ t, c, ci }) => {
      const isActive = activeCi === null || activeCi === ci;
      const r = activeCi === null ? 2.8 : (isActive ? 3.6 : 1.8);
      const op = activeCi === null ? 0.55 : (isActive ? 0.9 : 0.06);
      const cx = px(t.valence + jitter(t.id, "x", t.mood_source)).toFixed(1);
      const cy = py(t.energy + jitter(t.id, "y", t.mood_source)).toFixed(1);
      const tip = `${t.name} — ${t.primary_artist} (${c.title})`;
      return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${clusterColor(ci, state.clusters.length)}" fill-opacity="${op}"><title>${escapeHtml(tip)}</title></circle>`;
    })
    .join("");

  // Środki ciężkości (średni nastrój i energia) dla każdej playlisty
  const centroids = state.clusters
    .map((c, ci) => {
      const items = rated.filter((item) => item.ci === ci);
      if (!items.length) return "";
      const avgV = items.reduce((s, x) => s + x.t.valence, 0) / items.length;
      const avgE = items.reduce((s, x) => s + x.t.energy, 0) / items.length;
      const cx = px(avgV).toFixed(1);
      const cy = py(avgE).toFixed(1);
      const op = activeCi === null || activeCi === ci ? 1 : 0.25;
      const r = activeCi === ci ? 7.5 : 5.5;
      const color = clusterColor(ci, state.clusters.length);
      return `<g class="mood-centroid" data-ci="${ci}" style="cursor:pointer;opacity:${op}">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" stroke="#ffffff" stroke-opacity="0.9" stroke-width="1.6">
          <title>${escapeHtml(c.title)} (${items.length} utw. · kliknij, aby podświetlić)</title>
        </circle>
      </g>`;
    })
    .join("");

  const label = (x, y, text, anchor = "start") =>
    `<text x="${x}" y="${y}" text-anchor="${anchor}" fill="#a7a7a7" font-size="11">${text}</text>`;
  const cornerBadge = (x, y, w, text, anchor) => {
    const rx = anchor === "end" ? x - w : x;
    return `<g pointer-events="none">
      <rect x="${rx}" y="${y - 11}" width="${w}" height="16" rx="4" fill="rgba(18,18,18,0.82)" />
      <text x="${anchor === "end" ? x - 6 : x + 6}" y="${y}" text-anchor="${anchor}" fill="#cfcfcf" font-size="10">${text}</text>
    </g>`;
  };

  $("#mood-map").innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Mapa nastrojów utworów">
      <rect x="${PAD}" y="${PAD}" width="${iw}" height="${ih}" fill="#141414" stroke="#303030" />
      <line x1="${px(0.5)}" y1="${PAD}" x2="${px(0.5)}" y2="${H - PAD}" stroke="#303030" stroke-dasharray="4 4" />
      <line x1="${PAD}" y1="${py(0.5)}" x2="${W - PAD}" y2="${py(0.5)}" stroke="#303030" stroke-dasharray="4 4" />
      ${dots}
      ${centroids}
      ${cornerBadge(PAD + 6, PAD + 16, 112, "smutne i intensywne", "start")}
      ${cornerBadge(W - PAD - 6, PAD + 16, 114, "radosne i intensywne", "end")}
      ${cornerBadge(PAD + 6, H - PAD - 8, 108, "smutne i spokojne", "start")}
      ${cornerBadge(W - PAD - 6, H - PAD - 8, 110, "radosne i spokojne", "end")}
      ${label(PAD, H - 18, "😢 smutny")}
      ${label(W - PAD, H - 18, "pogodny 😊", "end")}
      ${label(W / 2, H - 18, "nastrój", "middle")}
      ${label(PAD, PAD - 14, "⚡ energia ↑")}
    </svg>
  `;

  const counts = new Map();
  for (const { ci } of rated) counts.set(ci, (counts.get(ci) || 0) + 1);
  $("#mood-map-legend").innerHTML = state.clusters
    .map((c, ci) =>
      counts.get(ci)
        ? `<button type="button" class="legend-item ${activeCi === ci ? "active" : ""}" data-ci="${ci}">
            <span class="legend-dot" style="background:${clusterColor(ci, state.clusters.length)}"></span>
            ${escapeHtml(c.title)} (${counts.get(ci)})
          </button>`
        : ""
    )
    .join("");

  const toggleCi = (ci) => {
    state.activeMoodCluster = state.activeMoodCluster === ci ? null : ci;
    renderMoodMap();
  };
  document.querySelectorAll("#mood-map .mood-centroid").forEach((el) => {
    el.addEventListener("click", () => toggleCi(Number(el.dataset.ci)));
  });
  document.querySelectorAll("#mood-map-legend .legend-item").forEach((el) => {
    el.addEventListener("click", () => toggleCi(Number(el.dataset.ci)));
  });
}

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function csvEscape(val) {
  const s = String(val ?? "");
  return `"${s.replaceAll('"', '""')}"`;
}

function downloadClusterCsv(cluster) {
  const header = ["Wykonawca", "Tytuł", "Płyta", "Rok wydania", "Genre"];
  const rows = cluster.tracks.map((t) => [
    t.primary_artist || (t.artists || []).join(", "),
    t.name || "",
    t.album_name || "",
    t.release_year || "",
    (t.tags || []).join(" / "),
  ]);
  const csvBody = [header, ...rows].map((row) => row.map(csvEscape).join(",")).join("\r\n");
  const blob = new Blob(["\uFEFF" + csvBody], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const safeName = (cluster.title || "playlista").replace(/[\\/:*?"<>|]+/g, "_").slice(0, 60);
  a.href = url;
  a.download = `${safeName}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

init();