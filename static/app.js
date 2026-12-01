const state = {
  status: null,
  playlists: [],
  selectedPlaylistIds: new Set(),
  exclusionPresets: [],
  excludedPresets: new Set(),
  clusters: [],
  checkedClusters: new Set(),
  duplicates: null,
  recommendations: [],
  pollTimer: null,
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
  await refreshStatus();
}

function bindEvents() {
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
    if (cid) payload.spotify_client_id = cid;
    if (lfm) payload.lastfm_api_key = lfm;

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
    const isAuto = $("#analyze-mode").value === "auto";
    $("#num-clusters-wrap").classList.toggle("hidden", !isAuto);
  });

  $("#btn-sync-playlists").addEventListener("click", syncPlaylists);
  $("#btn-select-big").addEventListener("click", selectBigPlaylists);
  $("#btn-analyze").addEventListener("click", startAnalyze);
  $("#btn-instant-recluster").addEventListener("click", instantRecluster);
  $("#btn-save-selected-clusters").addEventListener("click", saveCheckedClusters);
  $("#btn-toggle-dups").addEventListener("click", () => {
    $("#duplicates-list").classList.toggle("hidden");
  });

  $("#btn-discover").addEventListener("click", () => runDiscover());
  $("#btn-create-discovery-playlist").addEventListener("click", createDiscoveryPlaylist);
  $("#btn-close-player").addEventListener("click", () => {
    $("#audio-el").pause();
    $("#mini-player").classList.add("hidden");
  });
}

async function refreshStatus() {
  const status = await api("/api/status");
  state.status = status;
  state.exclusionPresets = status.exclusion_presets || [];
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
      }),
    });
    applyClusterResult(res);
    toast("Przeliczono podział tematyczny!");
  } catch (e) {
    toast(e.message, true);
  }
}

function applyClusterResult(result) {
  state.clusters = result.clusters || [];
  state.duplicates = result.duplicates || null;
  state.checkedClusters = new Set(state.clusters.map((c) => c.cluster_id));

  $("#results-section").classList.remove("hidden");
  $("#stat-unique").textContent = result.filtered_tracks_count ?? result.total_unique_tracks ?? 0;
  $("#stat-clusters").textContent = state.clusters.length;
  const dupCount = state.duplicates?.exact_duplicate_instances || 0;
  $("#stat-dups").textContent = dupCount;
  if ($("#stat-excluded")) {
    $("#stat-excluded").textContent = result.excluded_count || 0;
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

function renderClusters() {
  const grid = $("#clusters-grid");
  grid.innerHTML = "";
  $("#checked-clusters-count").textContent = state.checkedClusters.size;

  for (const c of state.clusters) {
    const card = document.createElement("article");
    card.className = "cluster-card";

    const checked = state.checkedClusters.has(c.cluster_id) ? "checked" : "";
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
        <span class="pill">${c.tracks.length} utw.</span>
      </div>
      <div class="muted">${escapeHtml(c.description || "")}</div>
      <div class="tag-row">${tagsHtml}</div>
      <div class="muted"><strong>Artyści:</strong> ${escapeHtml((c.sample_artists || []).join(", "))}</div>
      <div class="btn-group">
        <button class="btn btn-secondary btn-sm btn-toggle-tracks">👁️ Podgląd utworów</button>
        <button class="btn btn-secondary btn-sm btn-cluster-discover">✨ Odkryj podobne</button>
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
      runDiscover(c.sample_artists || []);
    });

    card.querySelector(".btn-save-one").addEventListener("click", async () => {
      await saveClustersToSpotify([c]);
    });

    grid.appendChild(card);
  }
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
        <div class="track-artist">${escapeHtml(t.primary_artist)}${t.release_year ? ` • ${t.release_year}` : ""}${t.bpm ? ` • ${t.bpm} BPM` : ""}</div>
      </div>
      <button class="btn btn-ghost btn-sm btn-preview" title="Odsłuchaj 30s">▶</button>
      <select class="move-select" title="Przenieś do innej grupy">
        <option value="">Przenieś...</option>
        ${state.clusters
          .filter((other) => other.cluster_id !== cluster.cluster_id)
          .map((other) => `<option value="${other.cluster_id}">${escapeHtml(other.title.slice(0, 28))}</option>`)
          .join("")}
      </select>
      <button class="btn btn-ghost btn-sm btn-remove" title="Usuń z grupy">✕</button>
    `;

    row.querySelector(".btn-preview").addEventListener("click", () => playPreview(t));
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

async function runDiscover(seedArtists = null) {
  const source = $("#discover-source").value;
  const playlistIds = source === "selected" ? Array.from(state.selectedPlaylistIds) : [];
  $("#discover-loading").classList.remove("hidden");
  $("#discover-grid").innerHTML = "";

  try {
    const res = await api("/api/discover", {
      method: "POST",
      body: JSON.stringify({
        playlist_ids: playlistIds,
        seed_artists: seedArtists || [],
        limit: 24,
        ...getExclusionPayload(),
      }),
    });
    state.recommendations = res.recommendations || [];
    renderRecommendations();
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("#discover-loading").classList.add("hidden");
  }
}

function renderRecommendations() {
  const grid = $("#discover-grid");
  grid.innerHTML = "";
  $("#discover-toolbar").classList.toggle("hidden", state.recommendations.length === 0);

  if (state.recommendations.length === 0) {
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
        <div class="track-artist">${escapeHtml(r.primary_artist)}</div>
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

function escapeHtml(str) {
  return String(str || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

init();