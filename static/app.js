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
  rejectedTracks: [],
  rejectedSummary: {},
  dataCoverage: null,
  rejectedFilterReason: "all",
  rejectedFilterQuery: "",
  rejectedOnlyNoAudio: false,
  rejectedShownLimit: 100,
  buckets: { vibes: [], moods: [] },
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
  $("#opt-threshold")?.addEventListener("input", (ev) => {
    const val = Number(ev.target.value);
    $("#opt-threshold-val").textContent = val.toFixed(1);
    updateThresholdPreview();
  });
  $("#btn-toggle-rejected")?.addEventListener("click", () => {
    const body = $("#rejected-body");
    body.classList.toggle("hidden");
    $("#btn-toggle-rejected").textContent = body.classList.contains("hidden") ? "Pokaż" : "Ukryj";
    if (!body.classList.contains("hidden")) renderRejectedList();
  });
  $("#rejected-search")?.addEventListener("input", (ev) => {
    state.rejectedFilterQuery = ev.target.value.trim().toLowerCase();
    state.rejectedShownLimit = 100;
    renderRejectedList();
  });
  $("#rejected-only-no-audio")?.addEventListener("change", (ev) => {
    state.rejectedOnlyNoAudio = ev.target.checked;
    state.rejectedShownLimit = 100;
    renderRejectedList();
  });
  $("#btn-rejected-more")?.addEventListener("click", () => {
    state.rejectedShownLimit += 100;
    renderRejectedList();
  });
  $("#btn-export-rejected-csv")?.addEventListener("click", downloadRejectedCsv);
  $("#btn-toggle-insights")?.addEventListener("click", () => toggleBody("#insights-body", "#btn-toggle-insights"));
  $("#btn-toggle-bridge")?.addEventListener("click", () => toggleBody("#bridge-body", "#btn-toggle-bridge"));
  $("#bridge-min-playlists")?.addEventListener("change", renderBridgePanel);
  $("#btn-export-dups-csv")?.addEventListener("click", downloadDuplicatesCsv);
  $("#btn-create-bridge-playlist")?.addEventListener("click", createBridgePlaylist);
  $("#btn-export-missing-audio")?.addEventListener("click", downloadMissingAudioCsv);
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

  $("#btn-export-master-csv")?.addEventListener("click", downloadMasterCsv);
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
  state.buckets = status.buckets || { vibes: [], moods: [] };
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
    only_thematic: Boolean($("#opt-only-thematic")?.checked),
    score_threshold: Number($("#opt-threshold")?.value || 2.0),
    use_artist_rule: Boolean($("#opt-artist-rule")?.checked),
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
  state.rejectedTracks = result.rejected_tracks || [];
  state.rejectedSummary = result.rejected_summary || {};
  state.dataCoverage = result.data_coverage || null;
  state.rejectedFilterReason = "all";
  state.rejectedShownLimit = 100;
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
    toast(`Pominięto ${result.skipped_small_count} utworów poza grupami tematycznymi lub poniżej minimum (${$("#opt-min-tracks")?.value || 30}).`);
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
renderRejectedPanel();
loadInsights();
updateThresholdPreview();
}

function updateThresholdPreview() {
  const noteEl = $("#threshold-preview-note");
  if (!noteEl) return;
  const val = Number($("#opt-threshold")?.value || 2.0);
  const lowScore = state.rejectedTracks.filter((t) => t.reason_code === "low_score" && t.best_score !== null);
  if (lowScore.length === 0) {
    if (val < 2.0 && state.rejectedTracks.some((t) => t.reason_code === "ai_unassigned")) {
      noteEl.textContent = `💡 Przy progu ${val.toFixed(1)} kliknij „⚡ Przelicz układ natychmiast”, aby dociągnąć pominięte przez AI spójne mikro-grupy.`;
      noteEl.classList.remove("hidden");
    } else {
      noteEl.classList.add("hidden");
    }
    return;
  }
  const rescued = lowScore.filter((t) => t.best_score >= val).length;
  noteEl.textContent = `🎚️ Podgląd progu ${val.toFixed(1)}: odzyskasz ${rescued} z ${lowScore.length} utworów poniżej progu (kliknij „⚡ Przelicz układ natychmiast”).`;
  noteEl.classList.remove("hidden");
  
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

// Kolumny eksportu. Nagłówki odpowiadają Exportify, więc plik można wczytać z powrotem ("Wgraj CSV z Exportify").
// „Valence/Energy" to surowe dane ze Spotify; nasz końcowy wynik (z oceną AI) jest w osobnych kolumnach.
const CSV_COLUMNS = [
  ["Track URI", (t) => t.uri || (t.id ? `spotify:track:${t.id}` : "")],
  ["ISRC", (t) => t.isrc],
  ["Tytuł", (t) => t.name],
  ["Główny wykonawca", (t) => t.primary_artist || (t.artists || [])[0]],
  ["Wszyscy wykonawcy", (t) => (t.artists || []).join("; ")],
  ["Album", (t) => t.album_name],
  ["Rok wydania", (t) => t.release_year],
  ["Czas trwania (ms)", (t) => t.duration_ms],
  ["Czas trwania (min:sek)", (t) => formatMsToMinutes(t.duration_ms)],
  ["Popularność", (t) => t.popularity],
  ["Explicit", (t) => (t.explicit === null || t.explicit === undefined ? "" : t.explicit ? "true" : "false")],
  ["Wytwórnia", (t) => t.label],
  ["Tempo (BPM)", (t) => t.bpm],
  ["Valence (Nastrój)", (t) => t.spotify_valence],
  ["Energy (Energia)", (t) => t.spotify_energy],
  ["Danceability (Taneczność)", (t) => t.danceability],
  ["Acousticness (Akustyczność)", (t) => t.acousticness],
  ["Instrumentalness (Instrumentalność)", (t) => t.instrumentalness],
  ["Speechiness (Mowność)", (t) => t.speechiness],
  ["Liveness (Na żywo)", (t) => t.liveness],
  ["Loudness (Głośność dB)", (t) => t.loudness],
  ["Key (Tonacja)", (t) => t.key],
  ["Mode (Tryb)", (t) => t.mode],
  ["Time Signature (Metrum)", (t) => t.time_signature],
  ["Gatunki (Genres)", (t) => (t.genres_all && t.genres_all.length ? t.genres_all : t.tags || []).join(", ")],
  ["Nastrój końcowy (0-1)", (t) => t.valence],
  ["Energia końcowa (0-1)", (t) => t.energy],
  ["Źródło nastroju", (t) => t.mood_source],
  ["Playlisty źródłowe", (t) => (t.source_playlists || []).join("; ")],
];

function formatMsToMinutes(ms) {
  if (!ms) return "";
  const totalSec = Math.floor(ms / 1000);
  const m = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return `${m}:${sec < 10 ? "0" : ""}${sec}`;
}

function tracksToCsv(tracks) {
  const header = CSV_COLUMNS.map(([name]) => name);
  const rows = tracks.map((t) => CSV_COLUMNS.map(([, get]) => get(t)));
  return [header, ...rows].map((row) => row.map(csvEscape).join(";")).join("\r\n");
}

function saveCsv(fileBaseName, tracks) {
  const blob = new Blob(["\uFEFF" + tracksToCsv(tracks)], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const safeName = (fileBaseName || "playlista").replace(/[\\/:*?"<>|]+/g, "_").slice(0, 80);
  a.href = url;
  a.download = `${safeName}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function downloadClusterCsv(cluster) {
  saveCsv(cluster.title || "playlista", cluster.tracks || []);
}

function downloadMasterCsv() {
  const seen = new Set();
  const all = [];
  for (const c of state.clusters) {
    for (const t of c.tracks || []) {
      if (!seen.has(t.id)) {
        seen.add(t.id);
        all.push(t);
      }
    }
  }
  if (!all.length) {
    toast("Brak utworów do wyeksportowania — najpierw uruchom analizę.", true);
    return;
  }
  saveCsv(`SpotiFlow_Master_Biblioteka_${all.length}_utworow`, all);
  toast(`Wyeksportowano Master CSV: ${all.length} utworów ze wszystkimi danymi.`);
}

// --- Panel „Dlaczego odrzucone?” + Pokrycie danymi -----------------------------------------------

const REJECTED_REASON_LABELS = {
  all: "Wszystkie",
  low_score: "🐾 Sieroty (poniżej progu)",
  small_cluster: "🧩 Za mała grupa",
  no_data: "❔ Brak tagów",
  excluded: "🚫 Wykluczone",
  ai_unassigned: "🤖 Pominięte przez AI",
  trimmed: "✂️ Przycięte limitem",
};

function renderRejectedPanel() {
  const panel = $("#rejected-panel");
  if (!panel) return;
  const cov = state.dataCoverage;
  const totalRej = state.rejectedTracks.length;
  const hasAnything = totalRej > 0 || (cov && cov.missing_audio > 0);
  panel.classList.toggle("hidden", !hasAnything);
  if (!hasAnything) return;

  $("#rejected-total-count").textContent = totalRej;

  if (cov) {
    $("#coverage-note").textContent =
      `📊 Pokrycie danymi audio z Exportify: ${cov.with_audio} z ${cov.total_unique} unikalnych utworów (${cov.audio_pct}%). ` +
      (cov.missing_audio > 0
        ? `Brakuje danych dla ${cov.missing_audio} utworów — możesz wyeksportować listę i dograć je z Exportify.`
        : "Wszystkie utwory mają pełne dane audio!");
    $("#coverage-bar-fill").style.width = `${cov.audio_pct}%`;
    $("#btn-export-missing-audio")?.classList.toggle("hidden", cov.missing_audio === 0);
  }

  $("#btn-export-rejected-csv")?.classList.toggle("hidden", totalRej === 0);
  renderRejectedReasonChips();
  if (!$("#rejected-body").classList.contains("hidden")) {
    renderRejectedList();
  }
}

function renderRejectedReasonChips() {
  const box = $("#rejected-reason-chips");
  if (!box) return;
  box.innerHTML = "";

  const order = ["all", "low_score", "small_cluster", "no_data", "excluded", "ai_unassigned", "trimmed"];
  for (const code of order) {
    const count = code === "all" ? state.rejectedTracks.length : (state.rejectedSummary[code] || 0);
    if (code !== "all" && count === 0) continue;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `tag-suggestion-chip ${state.rejectedFilterReason === code ? "active" : ""}`;
    btn.textContent = `${REJECTED_REASON_LABELS[code] || code} (${count})`;
    btn.addEventListener("click", () => {
      state.rejectedFilterReason = code;
      state.rejectedShownLimit = 100;
      renderRejectedReasonChips();
      renderRejectedList();
    });
    box.appendChild(btn);
  }
}

function getFilteredRejectedTracks() {
  return state.rejectedTracks.filter((t) => {
    if (state.rejectedFilterReason !== "all" && t.reason_code !== state.rejectedFilterReason) {
      return false;
    }
    if (state.rejectedOnlyNoAudio && t.has_audio) {
      return false;
    }
    if (state.rejectedFilterQuery) {
      const hay = `${t.name} ${t.primary_artist} ${t.album_name || ""} ${t.reason_label || ""}`.toLowerCase();
      if (!hay.includes(state.rejectedFilterQuery)) return false;
    }
    return true;
  });
}

function renderRejectedList() {
  const listEl = $("#rejected-list");
  if (!listEl) return;
  const filtered = getFilteredRejectedTracks();
  const shown = filtered.slice(0, state.rejectedShownLimit);
  listEl.innerHTML = "";

  if (shown.length === 0) {
    listEl.innerHTML = `<p class="muted">Brak odrzuconych utworów dla wybranych filtrów.</p>`;
    $("#rejected-more-wrap")?.classList.add("hidden");
    return;
  }

  for (const t of shown) {
    const row = document.createElement("div");
    row.className = "rejected-row";
    const pillClass = t.reason_code === "excluded" ? "" : (t.reason_code === "no_data" ? "warn" : "neutral");
    const nearHtml = (t.top_candidates || []).length
      ? `<div class="near-buckets">Najbliżej: ${t.top_candidates
          .map((c) => `${escapeHtml(c.title)} (${c.score.toFixed(2)})`)
          .join(" · ")}</div>`
      : "";
    const noAudioHtml = !t.has_audio
      ? `<span class="reason-pill warn" title="Ten utwór nie ma danych z Exportify">⚠️ brak danych audio</span>`
      : "";
    const tagsHtml = (t.tags || []).length
      ? `<span class="reason-pill neutral">${escapeHtml(t.tags.slice(0, 3).join(", "))}</span>`
      : "";

    const pinHtml = t.reason_code !== "excluded" && (state.clusters.length || getPinOnlyBuckets().length)
      ? `<div class="btn-group" style="align-items:center;">
          <select class="move-select pin-bucket-select" title="Wybierz grupę, do której dodać utwór">
            <option value="">📌 Dodaj do grupy...</option>
            ${buildAssignOptionsHtml()}
          </select>
          <button class="btn btn-ghost btn-sm btn-pin-artist" title="Dodaj wszystkie odrzucone utwory tego artysty do wybranej grupy">👤 Artysta</button>
        </div>`
      : "";

    row.innerHTML = `
      <img src="${t.image_url || ""}" alt="" />
      <div class="rejected-meta">
        <div class="track-name">${escapeHtml(t.name)}</div>
        <div class="track-artist">${escapeHtml(t.primary_artist)}${t.release_year ? ` • ${t.release_year}` : ""}${t.bpm ? ` • ${t.bpm} BPM` : ""}</div>
        <div class="rejected-badges">
          <span class="reason-pill ${pillClass}">${escapeHtml(t.reason_label)}</span>
          ${noAudioHtml}
          ${tagsHtml}
        </div>
        ${nearHtml}
      </div>
      ${pinHtml}
      <button class="btn btn-ghost btn-sm btn-preview" title="Odsłuchaj 30s">▶</button>
    `;
    row.querySelector(".btn-preview").addEventListener("click", () => playPreview(t));
    const pinSel = row.querySelector(".pin-bucket-select");
    pinSel?.addEventListener("change", async (ev) => {
      const target = ev.target.value;
      if (!target) return;
      await assignRejected("track", t, target);
    });
    row.querySelector(".btn-pin-artist")?.addEventListener("click", async () => {
      const target = pinSel?.value;
      if (!target) {
        toast("Najpierw wybierz grupę z listy obok.", true);
        return;
      }
      await assignRejected("artist", t, target);
    });
    listEl.appendChild(row);
  }

  const remaining = filtered.length - shown.length;
  const moreWrap = $("#rejected-more-wrap");
  if (moreWrap) {
    moreWrap.classList.toggle("hidden", remaining <= 0);
    if (remaining > 0) {
      $("#btn-rejected-more").textContent = `Pokaż kolejne ${Math.min(100, remaining)} (zostało ${remaining})`;
    }
  }
}

function downloadRawCsv(fileBaseName, header, rows) {
  const csvBody = [header, ...rows].map((row) => row.map(csvEscape).join(";")).join("\r\n");
  const blob = new Blob(["\uFEFF" + csvBody], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const safeName = (fileBaseName || "raport").replace(/[\\/:*?"<>|]+/g, "_").slice(0, 80);
  a.href = url;
  a.download = `${safeName}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function downloadRejectedCsv() {
  const items = getFilteredRejectedTracks();
  if (!items.length) {
    toast("Brak odrzuconych utworów do wyeksportowania.", true);
    return;
  }
  const header = [
    "Track URI", "Tytuł", "Wykonawca", "Album", "Rok wydania",
    "Powód odrzucenia", "Kod powodu", "Najlepszy wynik", "Najbliższe koszyki",
    "Ma dane audio", "Tagi", "Playlisty źródłowe",
  ];
  const rows = items.map((t) => [
    t.uri,
    t.name,
    t.primary_artist,
    t.album_name || "",
    t.release_year || "",
    t.reason_label,
    t.reason_code,
    t.best_score ?? "",
    (t.top_candidates || []).map((c) => `${c.title} (${c.score.toFixed(2)})`).join(" | "),
    t.has_audio ? "tak" : "nie",
    (t.tags || []).join(", "),
    (t.source_playlists || []).join("; "),
  ]);
  downloadRawCsv(`SpotiFlow_Odrzucone_${items.length}`, header, rows);
  toast(`Wyeksportowano ${items.length} odrzuconych utworów do CSV.`);
}

function downloadMissingAudioCsv() {
  const missing = state.dataCoverage?.missing_audio_tracks || [];
  if (!missing.length) {
    toast("Wszystkie utwory mają już dane audio!");
    return;
  }
  const header = ["Track URI", "Tytuł", "Wykonawca", "Album", "Playlisty źródłowe"];
  const rows = missing.map((t) => [
    t.uri,
    t.name,
    t.primary_artist,
    t.album_name || "",
    (t.source_playlists || []).join("; "),
  ]);
  downloadRawCsv(`SpotiFlow_Brak_Danych_Audio_${missing.length}`, header, rows);
  toast(`Wyeksportowano listę ${missing.length} utworów bez danych audio.`);
}

// Koszyki, które nie mają dziś grupy (np. wszystkie utwory odpadły) — da się do nich tylko przypiąć na przyszłość.
function getPinOnlyBuckets() {
  const mode = $("#analyze-mode")?.value;
  const list = mode === "moods" ? (state.buckets.moods || []) : (mode === "vibes" ? (state.buckets.vibes || []) : []);
  const present = new Set(state.clusters.map((c) => c.bucket_key).filter(Boolean));
  return list.filter((b) => !present.has(b.key));
}

function buildAssignOptionsHtml() {
  const current = state.clusters
    .map((c) => `<option value="c:${escapeHtml(c.cluster_id)}">${escapeHtml((c.title || "").slice(0, 28))} (${c.tracks.length})</option>`)
    .join("");
  const pinOnly = getPinOnlyBuckets();
  const pinOnlyHtml = pinOnly.length
    ? `<optgroup label="Nowa grupa (po przeliczeniu)">${pinOnly
        .map((b) => `<option value="b:${escapeHtml(b.key)}">${escapeHtml(b.title.slice(0, 28))}</option>`)
        .join("")}</optgroup>`
    : "";
  return `<optgroup label="Obecne grupy">${current}</optgroup>${pinOnlyHtml}`;
}

async function persistPin(targetType, targetKey, bucketKey) {
  const res = await api("/api/feedback/pin", {
    method: "POST",
    body: JSON.stringify({ target_type: targetType, target_key: targetKey, bucket_key: bucketKey }),
  });
  setFeedbackCount(res.feedback_count);
}

// Dodaje odrzucony utwór (albo wszystkie odrzucone utwory artysty) do wybranej grupy.
// „c:<id>" = obecna grupa: przenosi od razu i, jeśli grupa ma stały klucz, zapamiętuje pinezkę.
// „b:<klucz>" = koszyk bez grupy: tylko pinezka, zadziała po „⚡ Przelicz układ natychmiast".
async function assignRejected(targetType, track, target) {
  const artistLow = (track.primary_artist || "").trim().toLowerCase();
  const movers = targetType === "artist"
    ? state.rejectedTracks.filter((r) => (r.primary_artist || "").trim().toLowerCase() === artistLow)
    : [track];
  const label = targetType === "artist" ? `artystę „${track.primary_artist}” (${movers.length} utw.)` : `utwór „${track.name}”`;
  const [kind, ref] = [target.slice(0, 1), target.slice(2)];

  try {
    if (kind === "b") {
      await persistPin(targetType, targetType === "artist" ? track.primary_artist : track.id, ref);
      toast(`📌 Zapamiętano: ${label}. Kliknij „⚡ Przelicz układ natychmiast”, żeby utworzyć grupę.`);
      return;
    }
    const cluster = state.clusters.find((c) => c.cluster_id === ref);
    if (!cluster) {
      toast("Nie znaleziono wybranej grupy — przelicz układ i spróbuj ponownie.", true);
      return;
    }
    let remembered = false;
    if (cluster.bucket_key) {
      await persistPin(targetType, targetType === "artist" ? track.primary_artist : track.id, cluster.bucket_key);
      remembered = true;
    }
    const have = new Set(cluster.tracks.map((x) => x.id));
    for (const m of movers) {
      if (!have.has(m.id)) cluster.tracks.unshift(m);
    }
    const moved = new Set(movers.map((m) => m.id));
    state.rejectedTracks = state.rejectedTracks.filter((r) => !moved.has(r.id));
    state.rejectedSummary = {};
    for (const r of state.rejectedTracks) {
      state.rejectedSummary[r.reason_code] = (state.rejectedSummary[r.reason_code] || 0) + 1;
    }
    renderClusters();
    renderRejectedPanel();
    updateThresholdPreview();
    toast(
      `Dodano ${label} do „${cluster.title}”. ` +
        (remembered ? "Zapamiętano na przyszłe przeliczenia." : "Ta grupa nie ma stałego klucza (tryb AI/auto) — przypisanie działa tylko do czasu przeliczenia.")
    );
  } catch (e) {
    toast(e.message, true);
  }
}


// Start the application after the page markup has been loaded.
init().catch((error) => {
  console.error("Nie udało się uruchomić SpotiFlow:", error);
  const message = error?.message || "Nieznany błąd inicjalizacji.";
  if (typeof toast === "function" && document.querySelector("#toast-container")) {
    toast(`Błąd uruchamiania aplikacji: ${message}`, true);
  }
});


// --- Audio DNA + duplikaty / utwory-pomosty -------------------------------------------------------

function toggleBody(bodySel, btnSel) {
  const body = $(bodySel);
  body.classList.toggle("hidden");
  $(btnSel).textContent = body.classList.contains("hidden") ? "Pokaż" : "Ukryj";
}

let insightsRequestId = 0;

async function loadInsights() {
  const ids = Array.from(state.selectedPlaylistIds);
  if (!ids.length) return;
  const requestId = ++insightsRequestId;
  try {
    const data = await api("/api/insights", { method: "POST", body: JSON.stringify({ playlist_ids: ids }) });
    if (requestId !== insightsRequestId) return; // przyszła nowsza odpowiedź
    state.insights = data;
    renderInsightsPanel();
    renderBridgePanel();
  } catch (e) {
    $("#insights-panel")?.classList.add("hidden");
    $("#bridge-panel")?.classList.add("hidden");
  }
}

function plDays(n) {
  return n === 1 ? "dzień" : "dni";
}

function dnaBars(buckets) {
  return buckets
    .map(
      (b) => `<div class="dna-row" title="${b.count} utworów">
        <span>${escapeHtml(b.label)}</span>
        <div class="progress-track"><div class="progress-fill" style="width:${b.pct}%"></div></div>
        <span class="dna-pct">${b.pct}%</span>
      </div>`
    )
    .join("");
}

function dnaBlock(title, note, inner) {
  return `<div class="dna-block"><h4>${title}</h4>${note ? `<p class="dna-note">${note}</p>` : ""}${inner}</div>`;
}

function renderInsightsPanel() {
  const d = state.insights;
  const panel = $("#insights-panel");
  if (!d || !d.unique_tracks) {
    panel?.classList.add("hidden");
    return;
  }
  panel.classList.remove("hidden");

  const dur = d.duration;
  const parts = [];
  if (dur.days > 0) parts.push(`${dur.days} ${plDays(dur.days)}`);
  parts.push(`${dur.hours} godz.`, `${dur.minutes} min`);
  const partial = dur.tracks_with_duration < d.unique_tracks ? " (część utworów nie ma podanej długości)" : "";
  $("#insights-time").textContent =
    `🎧 ${d.unique_tracks} unikalnych utworów = ${parts.join(", ")} ciągłego grania bez powtórek${partial}.`;

  const moodNote = (measured) =>
    measured
      ? `Na podstawie ${measured} z ${d.unique_tracks} utworów (dane audio z Exportify lub ocena AI).`
      : "Brak danych — wgraj playlisty przez Exportify albo włącz ocenę AI.";

  const mostWanted = (d.most_wanted || []).length
    ? `<ol class="dna-list">${d.most_wanted
        .map(
          (t) =>
            `<li><strong>${escapeHtml(t.name)}</strong> — ${escapeHtml(t.primary_artist)} <span class="muted">(${t.playlist_count} playlist)</span></li>`
        )
        .join("")}</ol>`
    : `<p class="muted">Żaden utwór nie występuje w więcej niż jednej playliście.</p>`;

  const topArtists = (d.top_artists || []).length
    ? `<ol class="dna-list">${d.top_artists
        .map((a) => `<li><strong>${escapeHtml(a.artist)}</strong> <span class="muted">(${a.tracks} utworów)</span></li>`)
        .join("")}</ol>`
    : `<p class="muted">Brak danych.</p>`;

  $("#insights-body").innerHTML = `<div class="dna-grid">
    ${dnaBlock("🎭 Nastrój (valence)", moodNote(d.valence.measured), dnaBars(d.valence.buckets))}
    ${dnaBlock("⚡ Energia", moodNote(d.energy.measured), dnaBars(d.energy.buckets))}
    ${dnaBlock("🕰️ Wehikuł czasu", `Rok wydania albumu (${d.decades.with_year} z ${d.unique_tracks} utworów). Składanki i reedycje mogą zawyżać nowsze lata.`, dnaBars(d.decades.buckets))}
    ${renderCountriesBlock(d.countries)}
    ${dnaBlock("🏆 Osobisty hymn", "Utwory obecne w największej liczbie Twoich playlist.", mostWanted)}
    ${dnaBlock("👑 Top 5 artystów", "Według liczby unikalnych utworów.", topArtists)}
  </div>`;
}

function bridgeTracks() {
  const min = Number($("#bridge-min-playlists")?.value || 2);
  return (state.insights?.repeated_tracks || []).filter((t) => t.playlist_count >= min);
}

function renderBridgePanel() {
  const panel = $("#bridge-panel");
  const all = state.insights?.repeated_tracks || [];
  panel.classList.toggle("hidden", all.length === 0);
  if (!all.length) return;

  const bridges = bridgeTracks();
  $("#bridge-count").textContent = all.length;
  $("#btn-create-bridge-playlist").disabled = bridges.length === 0;
  $("#btn-create-bridge-playlist").textContent = `👯 Utwórz playlistę z pomostów (${bridges.length})`;
  const shown = bridges.slice(0, 100);
  $("#bridge-list").innerHTML =
    (shown
      .map(
        (t) => `<div class="bridge-row"><strong>${escapeHtml(t.name)}</strong> — ${escapeHtml(t.primary_artist)}
          <small>${t.playlist_count} playlist · ${t.occurrences}× · ${escapeHtml(t.playlists.join(", "))}</small></div>`
      )
      .join("") || `<p class="muted">Żaden utwór nie spełnia tego progu.</p>`) +
    (bridges.length > shown.length ? `<p class="muted">…i ${bridges.length - shown.length} kolejnych (pełna lista w CSV).</p>` : "");
}

function downloadDuplicatesCsv() {
  const rows = state.insights?.repeated_tracks || [];
  if (!rows.length) {
    toast("Brak duplikatów do wyeksportowania.", true);
    return;
  }
  const header = ["Tytuł", "Wykonawca", "Liczba wystąpień", "Liczba playlist", "Playlisty", "URI"];
  const lines = [header, ...rows.map((t) => [t.name, t.primary_artist, t.occurrences, t.playlist_count, t.playlists.join("; "), t.uri])];
  const csv = lines.map((r) => r.map(csvEscape).join(";")).join("\r\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `SpotiFlow_Duplikaty_${rows.length}_utworow.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  toast(`Wyeksportowano raport duplikatów: ${rows.length} utworów.`);
}

async function createBridgePlaylist() {
  const bridges = bridgeTracks();
  if (!bridges.length) return;
  const min = Number($("#bridge-min-playlists").value);
  const btn = $("#btn-create-bridge-playlist");
  btn.disabled = true;
  try {
    const res = await api("/api/playlists/create", {
      method: "POST",
      body: JSON.stringify({
        playlists: [
          {
            name: `Pomosty (${min}+ playlist)`,
            description: `Utwory obecne w co najmniej ${min} Twoich playlistach (${bridges.length} utworów) — stworzone w SpotiFlow`,
            track_uris: bridges.map((t) => t.uri),
            public: $("#opt-public-playlists").checked,
          },
        ],
      }),
    });
    toast(`Utworzono playlistę z ${bridges.length} utworów-pomostów!`);
    await loadPlaylists();
    return res;
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = bridges.length === 0;
  }
}


function countryLabel(code) {
  if (code === "LATAM") return "🌎 Ameryka Łacińska";
  let name = code;
  try {
    name = new Intl.DisplayNames(["pl"], { type: "region" }).of(code) || code;
  } catch (e) {}
  const flag = /^[A-Z]{2}$/.test(code)
    ? String.fromCodePoint(...[...code].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65))
    : "🏳️";
  return `${flag} ${name}`;
}

function renderCountriesBlock(c) {
  const buckets = c.buckets.map((b) => ({ label: countryLabel(b.code), count: b.count, pct: b.pct }));
  if (c.other.count > 0) buckets.push({ label: "🌐 Pozostałe kraje", count: c.other.count, pct: c.other.pct });
  const note = c.known
    ? `Znany kraj: ${c.known} z ${c.known + c.unknown} utworów (AI: ${c.via_ai}, tagi gatunkowe: ${c.via_tags}).`
    : "Kraju nie ustalono dla żadnego utworu — użyj przycisku poniżej.";
  const btn = c.artists_unresolved
    ? `<button id="btn-label-countries" class="btn btn-secondary btn-sm" onclick="labelCountries()">🤖 Rozpoznaj kraje wykonawców (AI) — ${c.artists_unresolved} do sprawdzenia</button>`
    : `<p class="dna-note">✅ Wszyscy wykonawcy sprawdzeni.</p>`;
  return dnaBlock("🌍 Skąd jest Twoja muzyka", note, (buckets.length ? dnaBars(buckets) : "") + btn);
}

async function labelCountries() {
  const btn = $("#btn-label-countries");
  const todo = state.insights?.countries?.artists_unresolved || 0;
  if (btn) {
    btn.disabled = true;
    btn.textContent = `⏳ Pytam AI o ${todo} wykonawców (ok. ${Math.max(1, Math.ceil(todo / 180))} min)…`;
  }
  try {
    const res = await api("/api/insights/countries", {
      method: "POST",
      body: JSON.stringify({ playlist_ids: Array.from(state.selectedPlaylistIds) }),
    });
    if (res.error) toast(res.error, true);
    else toast(`Rozpoznano kraj: ${res.labeled}, nieustalone: ${res.unknown}${res.missing ? `, pominięte przez model: ${res.missing}` : ""}.`);
  } catch (e) {
    toast(e.message, true);
  }
  await loadInsights();
}
