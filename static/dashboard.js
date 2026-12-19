let portfolioChart = null;
let cardHistoryChart = null;
let refreshActive = false;

window.addEventListener("DOMContentLoaded", () => {
  setupChart();
  setupCollectionTools();
  setupCardInteractions();
  setupWishlist();
  setupRefresh();
  setupDialogClosers();
  drawSparklines();
  setupCardTilt();
  const linkedCard = new URLSearchParams(window.location.search).get("card");
  if (linkedCard) openCard(linkedCard);
});

function setupChart() {
  const canvas = document.getElementById("valueChart");
  const dataNode = document.getElementById("historyData");
  if (!canvas || !dataNode || !window.Chart) return;
  const allRows = JSON.parse(dataNode.textContent || "[]");
  let activeRows = filterRows(allRows, 180);
  portfolioChart = new Chart(canvas, {
    type: "line",
    data: chartData(activeRows, chartTheme(), "Collection Value"),
    options: chartOptions(chartTheme(), true),
  });
  renderRangeChange(activeRows);
  document.querySelectorAll("[data-days]").forEach(button => {
    button.addEventListener("click", () => {
      document.querySelectorAll("[data-days]").forEach(item => item.classList.remove("active"));
      button.classList.add("active");
      activeRows = filterRows(allRows, Number(button.dataset.days || 0));
      portfolioChart.data = chartData(activeRows, chartTheme(), "Collection Value");
      portfolioChart.update();
      renderRangeChange(activeRows);
    });
  });
  window.addEventListener("themechange", () => {
    const theme = chartTheme();
    portfolioChart.data = chartData(activeRows, theme, "Collection Value");
    portfolioChart.options = chartOptions(theme, true);
    portfolioChart.update();
    if (cardHistoryChart) {
      cardHistoryChart.data.datasets[0].borderColor = theme.line;
      cardHistoryChart.options = chartOptions(theme, true);
      cardHistoryChart.update();
    }
  });
}

function renderRangeChange(rows) {
  const node = document.getElementById("rangeChange");
  if (!node) return;
  const first = rows[0]?.value;
  const last = rows[rows.length - 1]?.value;
  if (rows.length < 2 || !first || last == null) {
    node.hidden = true;
    return;
  }
  const delta = last - first;
  const pct = (delta / first) * 100;
  const sign = delta >= 0 ? "+" : "-";
  node.hidden = false;
  node.className = `range-change ${delta >= 0 ? "positive" : "negative"}`;
  node.textContent = `${delta >= 0 ? "▲" : "▼"} ${sign}${window.tcgMoney(Math.abs(delta))} (${sign}${Math.abs(pct).toFixed(1)}%) since ${rows[0].date}`;
}

function axisMoney(value) {
  const number = Number(value);
  return Math.abs(number) >= 100 ? `$${Math.round(number).toLocaleString("en-US")}` : `$${number.toFixed(2)}`;
}

function drawSparklines() {
  document.querySelectorAll(".sparkline[data-series]").forEach(node => {
    let series = [];
    try { series = JSON.parse(node.dataset.series || "[]"); } catch (_) { return; }
    if (series.length < 2) return;
    const width = 120;
    const height = 30;
    const min = Math.min(...series);
    const span = (Math.max(...series) - min) || 1;
    const points = series.map((value, index) => {
      const x = (index / (series.length - 1)) * width;
      const y = height - 3 - ((value - min) / span) * (height - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    const direction = series[series.length - 1] >= series[0] ? "up" : "down";
    node.dataset.direction = direction;
    node.innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true"><polygon points="0,${height} ${points.join(" ")} ${width},${height}"></polygon><polyline points="${points.join(" ")}"></polyline></svg>`;
  });
}

// Pointer-driven tilt and glare for card art. Foil and etched cards also get a rainbow sheen.
function setupCardTilt() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  document.addEventListener("pointermove", event => {
    if (event.pointerType === "touch") return;
    const art = event.target.closest?.(".card-list[data-view='binder'] .card-image-link, .drawer-card-art");
    if (!art) return;
    const box = art.getBoundingClientRect();
    const x = (event.clientX - box.left) / box.width;
    const y = (event.clientY - box.top) / box.height;
    art.style.setProperty("--tilt-x", `${((0.5 - y) * 16).toFixed(2)}deg`);
    art.style.setProperty("--tilt-y", `${((x - 0.5) * 16).toFixed(2)}deg`);
    art.style.setProperty("--glare-x", `${(x * 100).toFixed(1)}%`);
    art.style.setProperty("--glare-y", `${(y * 100).toFixed(1)}%`);
    art.classList.add("tilting");
    if (!art.dataset.tiltBound) {
      art.dataset.tiltBound = "1";
      art.addEventListener("pointerleave", () => {
        art.classList.remove("tilting");
        ["--tilt-x", "--tilt-y"].forEach(name => art.style.removeProperty(name));
      });
    }
  });
}

function chartData(rows, theme, label) {
  return {
    labels: rows.map(row => row.date),
    datasets: [{
      label,
      data: rows.map(row => row.value),
      borderColor: theme.line,
      backgroundColor: theme.fill,
      borderWidth: 2,
      fill: true,
      tension: 0.25,
      pointRadius: rows.length < 12 ? 3 : 0,
    }],
  };
}

function chartOptions(theme, currencyTicks) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { intersect: false, mode: "index" },
    plugins: {
      legend: { display: false },
      tooltip: { backgroundColor: theme.tooltipBg, titleColor: theme.text, bodyColor: theme.text, borderColor: theme.grid, borderWidth: 1 },
    },
    scales: {
      x: { grid: { color: theme.grid }, ticks: { color: theme.tick, maxTicksLimit: 6 } },
      y: { beginAtZero: false, grid: { color: theme.grid }, ticks: { color: theme.tick, callback: value => currencyTicks ? axisMoney(value) : value } },
    },
  };
}

function chartTheme() {
  const styles = getComputedStyle(document.documentElement);
  return {
    line: cssVar(styles, "--chart-line", "#2563eb"),
    fill: cssVar(styles, "--chart-fill", "rgba(37, 99, 235, 0.10)"),
    grid: cssVar(styles, "--chart-grid", "rgba(100, 116, 139, 0.22)"),
    tick: cssVar(styles, "--chart-tick", "#667085"),
    text: cssVar(styles, "--text", "#111827"),
    tooltipBg: cssVar(styles, "--surface", "#ffffff"),
  };
}

function cssVar(styles, name, fallback) {
  return styles.getPropertyValue(name).trim() || fallback;
}

function filterRows(rows, days) {
  if (!days || rows.length === 0) return rows;
  const cutoff = new Date(rows[rows.length - 1].date);
  cutoff.setDate(cutoff.getDate() - days);
  return rows.filter(row => new Date(row.date) >= cutoff);
}

function setupCollectionTools() {
  const search = document.getElementById("collectionSearch");
  const game = document.getElementById("gameFilter");
  const sort = document.getElementById("sortCards");
  const list = document.getElementById("cardList");
  if (!list) return;
  const summary = document.getElementById("collectionSummary");
  const cards = Array.from(list.querySelectorAll(".card-row"));
  const apply = () => {
    const term = (search?.value || "").trim().toLowerCase();
    const gameValue = game?.value || "all";
    const sortValue = sort?.value || "value";
    cards.forEach(card => {
      card.hidden = !((!term || card.dataset.name.includes(term)) && (gameValue === "all" || card.dataset.game === gameValue || (gameValue === "graded" && card.dataset.graded === "yes")));
    });
    const visible = cards.filter(card => !card.hidden);
    visible.sort((a, b) => compareCards(a, b, sortValue)).forEach(card => list.appendChild(card));
    if (summary) {
      const usdValue = visible.filter(card => card.dataset.currency === "USD").reduce((sum, card) => sum + Number(card.dataset.value || 0), 0);
      const count = visible.length === cards.length ? `${cards.length} rows` : `${visible.length} of ${cards.length} rows`;
      summary.textContent = visible.length ? `${count} · ${window.tcgMoney(usdValue)}` : "No cards match these filters";
    }
    savePreference("tcg-sort", sortValue);
  };
  const savedSort = readPreference("tcg-sort");
  if (sort && savedSort && Array.from(sort.options).some(option => option.value === savedSort)) sort.value = savedSort;
  [search, game, sort].forEach(control => control?.addEventListener("input", apply));
  apply();

  const viewButtons = Array.from(document.querySelectorAll("[data-view]")).filter(button => button.tagName === "BUTTON");
  const setView = view => {
    list.dataset.view = view;
    viewButtons.forEach(button => {
      const active = button.dataset.view === view;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    savePreference("tcg-view", view);
  };
  viewButtons.forEach(button => button.addEventListener("click", () => setView(button.dataset.view)));
  setView(readPreference("tcg-view") === "binder" ? "binder" : "list");

  document.addEventListener("keydown", event => {
    if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
    if (document.querySelector("dialog[open]") || event.target.closest("input, select, textarea, [contenteditable]")) return;
    event.preventDefault();
    search?.focus();
    search?.scrollIntoView({ block: "center" });
  });
}

function readPreference(key) {
  try { return localStorage.getItem(key); } catch (_) { return null; }
}

function savePreference(key, value) {
  try { localStorage.setItem(key, value); } catch (_) { /* Preferences are optional. */ }
}

function compareCards(a, b, sortValue) {
  if (sortValue === "change") return Math.abs(Number(b.dataset.change || 0)) - Math.abs(Number(a.dataset.change || 0));
  if (sortValue === "name") return a.dataset.name.localeCompare(b.dataset.name);
  if (sortValue === "game") return a.dataset.game.localeCompare(b.dataset.game);
  if (sortValue === "unpriced") return a.dataset.priced.localeCompare(b.dataset.priced);
  if (sortValue === "profit") return Number(b.dataset.profit || 0) - Number(a.dataset.profit || 0);
  return Number(b.dataset.value || 0) - Number(a.dataset.value || 0);
}

function setupCardInteractions() {
  document.querySelectorAll("[data-card-id]").forEach(row => row.addEventListener("click", () => openCard(row.dataset.cardId)));
  document.querySelectorAll("[data-open-card]").forEach(row => row.addEventListener("click", () => openCard(row.dataset.openCard)));
}

async function openCard(cardId) {
  if (!cardId) return;
  const dialog = document.getElementById("cardDialog");
  const content = document.getElementById("cardDialogContent");
  content.innerHTML = '<div class="drawer-loading"><strong>Loading card details...</strong></div>';
  dialog.showModal();
  try {
    const card = await window.tcgApiFetch(`/api/cards/${encodeURIComponent(cardId)}`);
    renderCardDetail(card);
  } catch (error) {
    content.innerHTML = `<div class="empty-state"><h3>Could not open card</h3><p>${window.tcgEscape(error.message)}</p></div>`;
  }
}

function renderCardDetail(card) {
  const content = document.getElementById("cardDialogContent");
  const comic = window.tcgSlab.isComic(card.game);
  const slab = card.grader ? { grader: card.grader, grade: card.grade, label: card.grade_label, comic } : null;
  const ownValue = card.graded_basis === "own";
  const marketValue = card.graded_basis === "market";
  const source = ownValue ? "Your graded value"
    : marketValue ? `<a href="${window.tcgEscapeAttr(card.graded_uri)}" target="_blank" rel="noopener">PriceCharting</a> graded price`
    : window.tcgEscape(card.source || "Price source unavailable");
  const certUrl = slab ? window.tcgSlab.certUrl(card) : "";
  const copies = Number(card.quantity || 1);
  content.innerHTML = `
    <section class="drawer-hero">
      <div class="drawer-card-art" data-finish="${window.tcgEscapeAttr(card.finish || "regular")}">${card.image ? `<img src="${window.tcgEscapeAttr(card.image)}" alt="${window.tcgEscapeAttr(card.name)}">` : `<span>${window.tcgEscape(card.game)}</span>`}</div>
      <div class="drawer-card-heading">
        <div class="watch-title-line"><span class="badge badge-${window.tcgEscape(card.game)}">${window.tcgEscape(card.game)}</span>${card.stale ? '<span class="muted-pill">Last-known price</span>' : ''}</div>
        <h2 id="cardDialogTitle">${window.tcgEscape(card.name)}</h2>
        <p>${window.tcgEscape(card.set || "Set unknown")}</p>
        ${slab ? `<p class="slab-summary">${window.tcgEscape(window.tcgSlab.title(slab.grader, slab.grade, slab.label))}${card.cert ? ` · Cert ${window.tcgEscape(card.cert)}` : ""}</p>` : ""}
        <strong class="drawer-price">${window.tcgMoney(card.value, card.currency)}</strong>
        <small>${source}${ownValue ? "" : ` · ${window.tcgEscape(card.price_as_of || "not refreshed")}`}</small>
        ${certUrl ? `<a class="text-link" href="${window.tcgEscapeAttr(certUrl)}" target="_blank" rel="noopener">Verify cert</a>` : ""}
        ${card.uri && card.uri !== "#" ? `<a class="text-link" href="${window.tcgEscapeAttr(card.uri)}" target="_blank" rel="noopener">Open market page</a>` : ""}
      </div>
    </section>
    <section class="detail-metrics">
      <div><span>${slab ? "Ungraded market / card" : "Market / card"}</span><strong>${window.tcgMoney(card.price, card.market_currency || card.currency)}</strong></div>
      ${slab
        ? `<div><span>Graded value / ${comic ? "comic" : "card"}</span><strong>${card.graded_basis ? window.tcgMoney(card.unit_value) : "Not found"}</strong><small>${card.graded_basis ? [marketValue ? card.graded_note : "", gradePremium(card)].filter(Boolean).map(window.tcgEscape).join(" · ") : "Using the ungraded price for now"}</small></div>`
        : `<div><span>Condition estimate</span><strong>${window.tcgMoney(card.unit_value, card.currency)}</strong><small>${Math.round(Number(card.condition_multiplier || 1) * 100)}% of market</small></div>`}
      <div><span>Cost basis</span><strong>${card.buy_price == null ? "N/A" : window.tcgMoney(Number(card.buy_price) * Number(card.quantity || 1), card.currency)}</strong></div>
      <div><span>Unrealized P/L</span><strong class="${card.profit_loss == null ? "" : card.profit_loss >= 0 ? "positive" : "negative"}">${window.tcgMoney(card.profit_loss, card.currency)}</strong></div>
    </section>
    <section class="card-history-section">
      <div class="section-heading"><h3>Price History</h3><span>${card.history.length} ${card.history.length === 1 ? "point" : "points"}</span></div>
      <div class="mini-chart"><canvas id="cardHistoryCanvas"></canvas></div>
    </section>
    ${comic ? gradeLadderHtml(card) : ""}
    <details class="sale-panel" id="slabPanel" ${slab && !card.graded_basis ? "open" : ""}>
      <summary>${slab ? "Slab Details" : "Got It Graded?"}</summary>
      <form class="form-stack" id="slabForm">
        ${window.tcgSlab.fieldsHtml(card)}
        ${copies > 1 ? `<label class="field-label">Copies in this grade<input class="input" id="slabCopies" type="number" min="1" max="${copies}" value="${slab ? copies : 1}" required></label>` : ""}
        <a class="text-link" id="slabSoldLink" target="_blank" rel="noopener" hidden>See recent sold prices</a>
        <div class="dialog-actions">
          <button class="button" type="submit">${slab ? "Update Slab" : "Seal the Slab"}</button>
          ${slab ? '<button class="text-button danger-text" id="crackSlabButton" type="button">Crack it out</button>' : ""}
        </div>
      </form>
    </details>
    <form class="form-stack detail-edit-form" id="editCardForm">
      <div class="section-heading"><h3>Collection Details</h3>${slab ? "" : "<span>Condition values are estimates</span>"}</div>
      <label class="field-label">${comic ? "Comic name and PriceCharting ID" : "Card name or ID"}<input class="input" id="editCardName" value="${window.tcgEscapeAttr(card.editable_name || card.name)}" required></label>
      <div class="form-grid">
        <label class="field-label">Quantity<input class="input" id="editQuantity" type="number" min="1" value="${Number(card.quantity || 1)}" required></label>
        <label class="field-label">Purchase price / card<input class="input" id="editBuyPrice" type="number" min="0" step="0.01" value="${card.buy_price == null ? "" : Number(card.buy_price).toFixed(2)}"></label>
        ${slab ? `<input type="hidden" id="editCondition" value="${window.tcgEscapeAttr(card.condition || "NM")}">` : `<label class="field-label">Condition<select class="input" id="editCondition">${conditionOptions(card.condition)}</select></label>`}
        ${comic ? `<input type="hidden" id="editFinish" value="regular">` : `<label class="field-label">Finish<select class="input" id="editFinish">${finishOptions(card.finish)}</select></label>`}
      </div>
      <button class="button" type="submit">Save Changes</button>
    </form>
    <details class="sale-panel">
      <summary>Record a Sale</summary>
      <form class="form-stack" id="saleForm">
        <div class="form-grid">
          <label class="field-label">Quantity<input class="input" id="saleQuantity" type="number" min="1" max="${Number(card.quantity || 1)}" value="1" required></label>
          <label class="field-label">Sale price / card<input class="input" id="salePrice" type="number" min="0" step="0.01" required></label>
          <label class="field-label">Fees<input class="input" id="saleFees" type="number" min="0" step="0.01" value="0"></label>
          <label class="field-label">Shipping<input class="input" id="saleShipping" type="number" min="0" step="0.01" value="0"></label>
        </div>
        <label class="field-label">Notes<input class="input" id="saleNotes" maxlength="300"></label>
        <button class="button" type="submit">Complete Sale</button>
      </form>
    </details>
    <div class="danger-zone">
      <button class="text-button" id="archiveCardButton" type="button">Archive without sale</button>
      <button class="text-button danger-text" id="deleteCardButton" type="button">Delete permanently</button>
    </div>`;

  setupSlabForm(card, slab);
  drawCardHistory(card.history);
  document.getElementById("editCardForm").addEventListener("submit", event => updateCard(event, card.card_id));
  document.getElementById("saleForm").addEventListener("submit", event => sellCard(event, card.card_id));
  document.getElementById("archiveCardButton").addEventListener("click", () => archiveCard(card.card_id));
  document.getElementById("deleteCardButton").addEventListener("click", () => deleteCard(card.card_id));
}

// PriceCharting's price for each grade it lists, so a comic's grade can be weighed before sealing.
function gradeLadderHtml(card) {
  const rows = Object.entries(card.grade_prices || {}).sort((a, b) => Number(b[0]) - Number(a[0]));
  if (!rows.length) return "";
  const own = window.tcgSlab.number(card.grade);
  const cells = rows.map(([grade, price]) => `<li class="${grade === own ? "current" : ""}"><span>${window.tcgEscape(grade)}</span><strong>${window.tcgMoney(price)}</strong></li>`).join("");
  return `
    <section class="grade-ladder">
      <div class="section-heading"><h3>Price by Grade</h3><span><a href="${window.tcgEscapeAttr(card.uri)}" target="_blank" rel="noopener">PriceCharting</a> · not split by label type</span></div>
      <ul>${cells}</ul>
    </section>`;
}

function gradePremium(card) {
  const multiple = Number(card.unit_value) / Number(card.price);
  if (!card.price || (card.market_currency || "USD") !== "USD" || !Number.isFinite(multiple)) return "";
  return `${multiple.toFixed(1)}x the ungraded price`;
}

// The card art wears the case live while a grade is being chosen.
function setupSlabForm(card, slab) {
  const form = document.getElementById("slabForm");
  const art = document.querySelector("#cardDialogContent .drawer-card-art");
  const link = document.getElementById("slabSoldLink");
  const preview = chosen => {
    window.tcgSlab.dress(art, chosen);
    link.hidden = !chosen;
    if (chosen) link.href = window.tcgSlab.soldUrl(card, chosen);
  };
  window.tcgSlab.bind(form, card, preview);
  preview(slab);

  form.addEventListener("submit", async event => {
    event.preventDefault();
    const chosen = window.tcgSlab.current(form);
    if (!chosen) {
      window.tcgToast(slab ? "Use Crack it out to remove the grade" : "Choose a grading company", "error");
      return;
    }
    await saveSlab(card.card_id, { ...chosen, copies: document.getElementById("slabCopies")?.value }, art, slab ? "Slab updated" : "Slab sealed");
  });
  document.getElementById("crackSlabButton")?.addEventListener("click", async () => {
    if (!window.confirm("Remove the grade, cert number, and graded value from this card?")) return;
    await saveSlab(card.card_id, { grader: "", copies: document.getElementById("slabCopies")?.value }, art, "Back to a raw card");
  });
}

async function saveSlab(cardId, payload, art, message) {
  const buttons = document.querySelectorAll("#slabForm button");
  buttons.forEach(button => { button.disabled = true; });
  try {
    const result = await window.tcgApiFetch(`/api/cards/${cardId}/grade`, { method: "POST", body: JSON.stringify(payload) });
    if (payload.grader) art.classList.add("sealing");
    window.tcgToast(message, "success");
    setTimeout(() => { window.location.href = `/?card=${encodeURIComponent(result.card_id)}`; }, 900);
  } catch (error) {
    buttons.forEach(button => { button.disabled = false; });
    window.tcgToast(error.message, "error");
  }
}

function drawCardHistory(rows) {
  const canvas = document.getElementById("cardHistoryCanvas");
  if (!canvas || !window.Chart) return;
  cardHistoryChart?.destroy();
  cardHistoryChart = new Chart(canvas, {
    type: "line",
    data: chartData(rows, chartTheme(), "Unit Value"),
    options: chartOptions(chartTheme(), true),
  });
}

function conditionOptions(selected) {
  return [["M", "Mint"], ["NM", "Near Mint"], ["LP", "Lightly Played"], ["MP", "Moderately Played"], ["HP", "Heavily Played"], ["DMG", "Damaged"]]
    .map(([value, label]) => `<option value="${value}" ${value === selected ? "selected" : ""}>${label} (${value})</option>`).join("");
}

function finishOptions(selected) {
  return ["regular", "foil", "etched"].map(value => `<option value="${value}" ${value === selected ? "selected" : ""}>${value[0].toUpperCase()}${value.slice(1)}</option>`).join("");
}

async function updateCard(event, cardId) {
  event.preventDefault();
  const payload = {
    card_line: document.getElementById("editCardName").value,
    quantity: document.getElementById("editQuantity").value,
    buy_price: document.getElementById("editBuyPrice").value,
    condition: document.getElementById("editCondition").value,
    finish: document.getElementById("editFinish").value,
  };
  await performAndReload(`/api/cards/${cardId}`, { method: "PATCH", body: JSON.stringify(payload) }, "Card updated");
}

async function sellCard(event, cardId) {
  event.preventDefault();
  const payload = {
    quantity: document.getElementById("saleQuantity").value,
    unit_price: document.getElementById("salePrice").value,
    fees: document.getElementById("saleFees").value,
    shipping: document.getElementById("saleShipping").value,
    notes: document.getElementById("saleNotes").value,
  };
  await performAndReload(`/api/cards/${cardId}/sell`, { method: "POST", body: JSON.stringify(payload) }, "Sale recorded");
}

async function archiveCard(cardId) {
  if (!window.confirm("Archive this card and remove it from the active collection?")) return;
  await performAndReload(`/api/cards/${cardId}/archive`, { method: "POST", body: JSON.stringify({}) }, "Card archived");
}

async function deleteCard(cardId) {
  if (!window.confirm("Permanently delete this card? This does not create a sale record.")) return;
  await performAndReload(`/api/cards/${cardId}`, { method: "DELETE" }, "Card deleted");
}

async function performAndReload(url, options, message) {
  try {
    await window.tcgApiFetch(url, options);
    window.tcgToast(message, "success");
    setTimeout(() => window.location.reload(), 450);
  } catch (error) {
    window.tcgToast(error.message, "error");
  }
}

function setupWishlist() {
  document.getElementById("addWishlistButton")?.addEventListener("click", () => openWishlistEditor());
  document.getElementById("emptyWishlistButton")?.addEventListener("click", () => openWishlistEditor());
  document.querySelectorAll(".edit-wishlist").forEach(button => button.addEventListener("click", () => openWishlistEditor(JSON.parse(button.dataset.wishlist))));
  document.getElementById("wishlistForm")?.addEventListener("submit", saveWishlist);
  document.getElementById("deleteWishlistButton")?.addEventListener("click", deleteWishlist);
}

function openWishlistEditor(item = null) {
  document.getElementById("wishlistDialogTitle").textContent = item ? "Edit Wishlist Target" : "Add Wishlist Target";
  document.getElementById("wishlistId").value = item?.wishlist_id || "";
  document.getElementById("wishlistGame").value = item?.game || "MTG";
  document.getElementById("wishlistCardLine").value = item?.card_line || "";
  document.getElementById("wishlistOperator").value = item?.operator || "<";
  document.getElementById("wishlistTarget").value = item?.target_price ?? "";
  document.getElementById("wishlistAlert").checked = item?.alert_enabled ?? true;
  document.getElementById("deleteWishlistButton").hidden = !item;
  document.getElementById("wishlistDialog").showModal();
}

async function saveWishlist(event) {
  event.preventDefault();
  const wishlistId = document.getElementById("wishlistId").value;
  const payload = {
    game: document.getElementById("wishlistGame").value,
    card_line: document.getElementById("wishlistCardLine").value,
    operator: document.getElementById("wishlistOperator").value,
    target_price: document.getElementById("wishlistTarget").value,
    alert_enabled: document.getElementById("wishlistAlert").checked,
  };
  await performAndReload(wishlistId ? `/api/wishlist/${wishlistId}` : "/api/wishlist", { method: wishlistId ? "PATCH" : "POST", body: JSON.stringify(payload) }, "Wishlist saved");
}

async function deleteWishlist() {
  const wishlistId = document.getElementById("wishlistId").value;
  if (!wishlistId || !window.confirm("Delete this wishlist target?")) return;
  await performAndReload(`/api/wishlist/${wishlistId}`, { method: "DELETE" }, "Wishlist target deleted");
}

function setupRefresh() {
  const button = document.getElementById("refreshButton");
  button?.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await window.tcgApiFetch("/api/refresh", { method: "POST" });
      refreshActive = true;
      pollRefresh();
    } catch (error) {
      button.disabled = false;
      window.tcgToast(error.message, "error");
    }
  });
  checkExistingRefresh();
}

async function checkExistingRefresh() {
  try {
    const status = await window.tcgApiFetch("/api/refresh/status");
    if (["queued", "running"].includes(status.state)) {
      refreshActive = true;
      pollRefresh(status);
    }
  } catch (_) {
    // The status strip still shows persisted refresh information.
  }
}

async function pollRefresh(initial = null) {
  try {
    const status = initial || await window.tcgApiFetch("/api/refresh/status");
    renderRefreshStatus(status);
    if (["queued", "running"].includes(status.state)) {
      setTimeout(() => pollRefresh(), 1000);
    } else if (status.state === "complete" && refreshActive) {
      window.location.reload();
    } else if (status.state === "error") {
      document.getElementById("refreshButton").disabled = false;
      window.tcgToast(status.message || "Refresh failed", "error");
    }
  } catch (error) {
    document.getElementById("refreshButton").disabled = false;
    window.tcgToast(error.message, "error");
  }
}

function renderRefreshStatus(status) {
  const progress = document.getElementById("refreshProgress");
  const bar = document.getElementById("refreshProgressBar");
  const message = document.getElementById("refreshMessage");
  const button = document.getElementById("refreshButton");
  const running = ["queued", "running"].includes(status.state);
  progress.hidden = !running;
  button.disabled = running;
  button.textContent = running ? "Refreshing..." : "Refresh Prices";
  if (running) {
    const pct = status.total ? Math.round((status.current / status.total) * 100) : 2;
    bar.style.width = `${Math.max(2, pct)}%`;
    message.textContent = `${status.message || "Refreshing"} · ${status.current || 0} of ${status.total || 0}`;
  }
}

function setupDialogClosers() {
  document.querySelectorAll("[data-close-dialog]").forEach(button => button.addEventListener("click", () => button.closest("dialog")?.close()));
  document.querySelectorAll("dialog").forEach(dialog => dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  }));
}
