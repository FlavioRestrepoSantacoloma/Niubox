// NIUBOX Intel Dashboard
(function () {
  "use strict";

  const config = window.NIUBOX_CONFIG || {};
  let currentTab = "media";
  let mediaData = null;
  let regulatoryData = null;

  // ── Tab switching ─────────────────────────────────────────
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      currentTab = tab.dataset.tab;
      render();
    });
  });

  // ── Filter listeners ──────────────────────────────────────
  const filterIds = [
    "filter-relevance", "filter-source", "filter-doctype",
    "filter-tag", "filter-date-from", "filter-date-to", "filter-search",
  ];
  filterIds.forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("input", render);
    if (el) el.addEventListener("change", render);
  });

  // ── Data fetching ─────────────────────────────────────────
  async function fetchData() {
    try {
      const [mediaResp, regResp] = await Promise.all([
        fetch(config.mediaJsonUrl, { cache: "no-cache" }),
        fetch(config.regulatoryJsonUrl, { cache: "no-cache" }),
      ]);

      if (mediaResp.ok) mediaData = await mediaResp.json();
      if (regResp.ok) regulatoryData = await regResp.json();

      const ts = mediaData?.generated_at || regulatoryData?.generated_at || "";
      if (ts) {
        document.getElementById("last-updated").textContent =
          "Actualizado: " + new Date(ts).toLocaleString("es-CO");
      }

      populateFilters();
      render();
    } catch (err) {
      console.error("Error fetching data:", err);
      document.getElementById("cluster-list").innerHTML =
        '<div class="empty-state">Error al cargar datos. Verifica la configuración.</div>';
    }
  }

  // ── Populate filter dropdowns ─────────────────────────────
  function populateFilters() {
    const data = currentTab === "media" ? mediaData : regulatoryData;
    if (!data || !data.clusters) return;

    const clusters = data.clusters;
    const sources = new Set();
    const docTypes = new Set();
    const tags = new Set();

    clusters.forEach((c) => {
      (c.sources || []).forEach((s) => sources.add(s));
      if (c.doc_type) docTypes.add(c.doc_type);
      (c.tags || []).forEach((t) => tags.add(t));
    });

    _populateSelect("filter-source", [...sources].sort());
    _populateSelect("filter-doctype", [...docTypes].sort());
    _populateSelect("filter-tag", [...tags].sort());
  }

  function _populateSelect(id, options) {
    const el = document.getElementById(id);
    if (!el) return;
    const current = el.value;
    el.innerHTML = '<option value="">Todas</option>';
    options.forEach((opt) => {
      const o = document.createElement("option");
      o.value = opt;
      o.textContent = opt;
      el.appendChild(o);
    });
    el.value = current;
  }

  // ── Render ────────────────────────────────────────────────
  function render() {
    const data = currentTab === "media" ? mediaData : regulatoryData;
    const container = document.getElementById("cluster-list");

    if (!data || !data.clusters) {
      container.innerHTML = '<div class="loading">Cargando datos...</div>';
      return;
    }

    // Apply filters
    let clusters = data.clusters;
    const fRelevance = document.getElementById("filter-relevance").value;
    const fSource = document.getElementById("filter-source").value;
    const fDoctype = document.getElementById("filter-doctype").value;
    const fTag = document.getElementById("filter-tag").value;
    const fDateFrom = document.getElementById("filter-date-from").value;
    const fDateTo = document.getElementById("filter-date-to").value;
    const fSearch = document.getElementById("filter-search").value.toLowerCase().trim();

    if (fRelevance) clusters = clusters.filter((c) => c.relevance === fRelevance);
    if (fSource) clusters = clusters.filter((c) => (c.sources || []).includes(fSource));
    if (fDoctype) clusters = clusters.filter((c) => c.doc_type === fDoctype);
    if (fTag) clusters = clusters.filter((c) => (c.tags || []).includes(fTag));
    if (fDateFrom) {
      clusters = clusters.filter((c) => c.published_at && c.published_at >= fDateFrom);
    }
    if (fDateTo) {
      clusters = clusters.filter((c) => c.published_at && c.published_at <= fDateTo + "T23:59:59");
    }
    if (fSearch) {
      clusters = clusters.filter((c) => {
        const searchable = [
          c.headline, c.title,
          ...(c.entities || []),
          ...(c.tags || []),
          ...(c.summary_bullets || []),
        ].join(" ").toLowerCase();
        return searchable.includes(fSearch);
      });
    }

    // Stats
    document.getElementById("stat-total").textContent = clusters.length;
    document.getElementById("stat-relevant").textContent = clusters.filter((c) => c.relevance === "relevant").length;
    document.getElementById("stat-maybe").textContent = clusters.filter((c) => c.relevance === "maybe").length;
    document.getElementById("stat-new").textContent = clusters.filter((c) => c.is_new).length;

    if (clusters.length === 0) {
      container.innerHTML = '<div class="empty-state">No hay resultados con los filtros seleccionados.</div>';
      return;
    }

    // Sort: new first, then by date descending
    clusters.sort((a, b) => {
      if (a.is_new && !b.is_new) return -1;
      if (!a.is_new && b.is_new) return 1;
      return (b.published_at || "").localeCompare(a.published_at || "");
    });

    container.innerHTML = clusters.map(renderCard).join("");

    // Bind feedback buttons
    container.querySelectorAll(".feedback-btn").forEach((btn) => {
      btn.addEventListener("click", () => submitFeedback(btn));
    });

    // Re-populate filters for current tab
    populateFilters();
  }

  function renderCard(c) {
    const isNew = c.is_new;
    const cardClass = isNew ? "new-item" : c.relevance === "maybe" ? "maybe-item" : "";

    const tagsHtml = (c.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
    const bulletsHtml = (c.summary_bullets || []).map((b) => `<li>${esc(b)}</li>`).join("");

    return `
      <div class="cluster-card ${cardClass}" data-id="${c.id}">
        <div class="cluster-header">
          <div class="cluster-headline">
            <a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.headline || c.title || "Sin título")}</a>
            ${isNew ? '<span class="new-indicator">NUEVO</span>' : ""}
          </div>
          <span class="relevance-badge ${c.relevance}">${c.relevance}</span>
        </div>
        <div class="cluster-meta">
          ${esc(c.sources_display || "")} &middot; ${esc(c.doc_type || "")} &middot; ${esc(c.date_display || "")}
          ${c.item_count > 1 ? ` &middot; ${c.item_count} fuentes` : ""}
        </div>
        ${tagsHtml ? `<div class="tags">${tagsHtml}</div>` : ""}
        ${bulletsHtml ? `<ul class="summary-bullets">${bulletsHtml}</ul>` : ""}
        ${c.why_it_matters ? `<div class="why-matters">${esc(c.why_it_matters)}</div>` : ""}
        <div class="cluster-actions">
          <button class="btn btn-relevant feedback-btn" data-cluster="${c.id}" data-item="${c.id}" data-label="relevant">Relevante</button>
          <button class="btn btn-not-relevant feedback-btn" data-cluster="${c.id}" data-item="${c.id}" data-label="not_relevant">No relevante</button>
          <a href="${esc(c.url)}" target="_blank" rel="noopener" class="btn">Ver &rarr;</a>
        </div>
      </div>
    `;
  }

  // ── Feedback submission ───────────────────────────────────
  async function submitFeedback(btn) {
    const clusterId = parseInt(btn.dataset.cluster, 10);
    const itemId = parseInt(btn.dataset.item, 10);
    const label = btn.dataset.label;

    if (!config.feedbackUrl) {
      alert("Endpoint de feedback no configurado.");
      return;
    }

    try {
      const resp = await fetch(config.feedbackUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${config.feedbackToken}`,
        },
        body: JSON.stringify({
          cluster_id: clusterId || null,
          item_id: itemId || null,
          label: label,
        }),
      });

      if (resp.ok) {
        btn.classList.add("active");
        // Deactivate sibling
        const parent = btn.parentElement;
        parent.querySelectorAll(".feedback-btn").forEach((b) => {
          if (b !== btn) b.classList.remove("active");
        });
      } else {
        console.error("Feedback error:", resp.status);
      }
    } catch (err) {
      console.error("Feedback error:", err);
    }
  }

  // ── Utils ─────────────────────────────────────────────────
  function esc(str) {
    if (!str) return "";
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  // ── Init ──────────────────────────────────────────────────
  fetchData();

  // Auto-refresh
  if (config.refreshInterval) {
    setInterval(fetchData, config.refreshInterval);
  }
})();
