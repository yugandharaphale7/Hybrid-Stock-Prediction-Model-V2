const state = {
  data: null,
  activeView: "overview",
  activeBucket: "undervalued",
  activeFilter: "ALL",
  searchQuery: "",
  sortKey: "strength",
  sortAsc: false,
  donutChart: null,
  volumeChart: null,
  niftyChart: null,
  acIndex: -1,
  acItems: [],
};

const TAB_LABELS = {
  undervalued: "Undervalued",
  fair_value_computed: "Fair Value (DCF computed)",
  no_dcf: "DCF Not Applicable",
  overvalued: "Overvalued",
};

const fmtCur = (v) =>
  v == null || Number.isNaN(Number(v))
    ? "n/a"
    : "₹" + Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const fmtPct = (v, digits = 1) =>
  v == null || Number.isNaN(Number(v))
    ? "n/a"
    : `${Number(v) >= 0 ? "+" : ""}${(Number(v) * 100).toFixed(digits)}%`;

const fmtScore = (v) =>
  v == null || Number.isNaN(Number(v)) ? "--" : `${(Number(v) * 100).toFixed(1)}%`;

const fmtVolume = (v) =>
  v == null || Number.isNaN(Number(v)) ? "N/A" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });

const esc = (s) =>
  String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

function computeIstMarketState(istDate, holidays = []) {
  const yyyy = istDate.getFullYear();
  const mm = String(istDate.getMonth() + 1).padStart(2, "0");
  const dd = String(istDate.getDate()).padStart(2, "0");
  const dateStr = `${yyyy}-${mm}-${dd}`;
  if (holidays.includes(dateStr)) return "CLOSED - HOLIDAY";
  const day = istDate.getDay(); // 0=Sun, 6=Sat
  if (day === 0 || day === 6) return "CLOSED - WEEKEND";
  const mins = istDate.getHours() * 60 + istDate.getMinutes();
  if (mins >= 9 * 60 && mins < 9 * 60 + 15) return "PRE-OPEN";
  if (mins >= 9 * 60 + 15 && mins < 15 * 60 + 30) return "OPEN";
  return "CLOSED - AFTER HOURS";
}

function updateMarketBadge(istDate) {
  const badge = document.getElementById("market-badge");
  if (!badge) return;
  const holidays = state.data?.meta?.holidays || [];
  const mState = computeIstMarketState(istDate, holidays);
  if (mState === "OPEN") {
    badge.textContent = "[MARKET OPEN (EOD data)]";
    badge.className = "badge badge-live";
  } else if (mState === "PRE-OPEN") {
    badge.textContent = "[PRE-OPEN]";
    badge.className = "badge badge-pre";
  } else {
    badge.textContent = `[${mState}]`;
    badge.className = "badge badge-closed";
  }
}

function updateIstClock() {
  const el = document.getElementById("ist-clock");
  const now = new Date();
  const ist = new Date(now.getTime() + (now.getTimezoneOffset() + 330) * 60000);
  if (el) el.textContent = ist.toTimeString().slice(0, 8) + " IST";
  updateMarketBadge(ist);
}

function checkCdns() {
  const missing = [];
  if (typeof window.LightweightCharts === "undefined") missing.push("TradingView Lightweight Charts (4.1.3)");
  if (typeof window.Chart === "undefined") missing.push("Chart.js (4.4.1)");
  const warnEl = document.getElementById("cdn-warning");
  if (missing.length > 0 && warnEl) {
    warnEl.textContent = `CDN unavailable (${missing.join(", ")}). Tables and metrics remain active without charts.`;
    warnEl.classList.remove("hidden");
  }
}

async function fetchJson(url) {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function switchView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById(`view-${viewName}`)?.classList.add("active");
  document.querySelectorAll(".fn-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  if (viewName === "volume") renderVolumeChart();
}

function allSignalsFlat() {
  if (state.data?.all_signals) return state.data.all_signals;
  if (!state.data?.signals) return [];
  const s = state.data.signals;
  return [...(s.undervalued || []), ...(s.fair_value || []), ...(s.overvalued || [])];
}

function getBucketList(bucket) {
  const sigs = state.data?.signals || {};
  if (bucket === "undervalued") return sigs.undervalued || [];
  if (bucket === "overvalued") return sigs.overvalued || [];
  const fair = sigs.fair_value || [];
  if (bucket === "fair_value_computed") return fair.filter((s) => s.dcf_state === "computed");
  if (bucket === "no_dcf") return fair.filter((s) => s.dcf_state !== "computed");
  return [];
}

function findSignalOrRec(sym) {
  const q = sym.trim().toUpperCase();
  const sig = allSignalsFlat().find((x) => x.symbol.toUpperCase() === q);
  const rec = (state.data?.recommendations || []).find((x) => x.symbol.toUpperCase() === q);
  const pos = (state.data?.positions || []).find((x) => x.symbol.toUpperCase() === q);
  const stock = (state.data?.all_stocks || []).find((x) => String(x.symbol).toUpperCase() === q);
  if (sig || rec || pos || stock) return { sig, rec, pos, stock };
  const partial = allSignalsFlat().find((x) => x.symbol.toUpperCase().includes(q));
  return partial ? { sig: partial, rec: null, pos: null, stock: null } : null;
}

function renderAllStocks() {
  const rows = state.data?.all_stocks || [];
  const q = (document.getElementById("all-stocks-search")?.value || "").trim().toLowerCase();
  const action = document.getElementById("all-stocks-action")?.value || "ALL";
  const status = document.getElementById("all-stocks-status")?.value || "ALL";
  const list = rows.filter((s) => {
    const matchesQuery = !q || String(s.symbol || "").toLowerCase().includes(q) || String(s.company || "").toLowerCase().includes(q);
    const matchesAction = action === "ALL" || s.action === action || s.signal === action;
    const matchesStatus = status === "ALL" || s.status === status;
    return matchesQuery && matchesAction && matchesStatus;
  });
  const tbody = document.querySelector("#all-stocks-table tbody");
  if (!tbody) return;
  document.getElementById("all-stocks-count").textContent = `Showing ${list.length} of ${rows.length} discovered stocks`;
  tbody.innerHTML = list.length ? list.map((s) => {
    const cls = s.action === "BUY" ? "green" : s.action === "SELL" ? "red" : "amber";
    const statuses = s.analysis_status || {};
    const coverage = s.coverage == null ? "--" : `${s.coverage}/5`;
    return `<tr data-sym="${esc(s.symbol)}"><td><span class="sym-link">${esc(s.symbol)}</span></td><td class="dim">${esc(s.company || s.symbol)}</td><td>${esc(s.status || "--")}</td><td class="${cls}"><strong>${esc(s.action || s.signal || "HOLD")}</strong></td><td class="num">${fmtCur(s.price)}</td><td>${coverage}</td><td>${esc(statuses.ml || s.ml_status || "--")}</td><td>${esc(statuses.dcf || s.dcf_status || "--")}</td></tr>`;
  }).join("") : `<tr><td colspan="8" class="empty-cell">No stocks match the current filters.</td></tr>`;
  tbody.querySelectorAll("tr[data-sym]").forEach((tr) => tr.addEventListener("click", () => openDetail(tr.dataset.sym)));
}

function renderHeader() {
  const { meta } = state.data;
  updateIstClock();

  const gen = meta.generated_at ? meta.generated_at.replace("T", " ").slice(0, 19) : "--";
  document.getElementById("last-scan").textContent = `${gen} (${meta.scan_seconds ?? "--"}s)`;

  const asOfEl = document.getElementById("prices-as-of");
  if (asOfEl) asOfEl.textContent = meta.data_as_of ? `${meta.data_as_of} close` : "--";

  const staleEl = document.getElementById("stale-badge");
  if (staleEl) staleEl.classList.toggle("hidden", !meta.is_stale);

  const topTape = [...allSignalsFlat()]
    .filter((x) => x.action === "BUY" || x.action === "SELL")
    .sort((a, b) => (b.strength || 0) - (a.strength || 0))
    .slice(0, 20);

  const tapeEl = document.getElementById("ticker-tape");
  tapeEl.innerHTML = topTape
    .map((s) => {
      const cls = s.action === "BUY" ? "green" : "red";
      const dot = s.funded ? '<span class="funded-dot">●</span> ' : "";
      return `<span class="ticker-item" data-sym="${esc(s.symbol)}">${dot}<strong>${esc(s.symbol)}</strong> <span class="${cls}">${s.action}</span> ${fmtCur(s.price)} (${fmtScore(s.strength)})</span>`;
    })
    .join("");
  tapeEl.querySelectorAll(".ticker-item").forEach((el) => {
    el.addEventListener("click", () => openDetail(el.dataset.sym));
  });
}

function renderOverview() {
  const meta = state.data?.meta || {};
  const market = state.data?.market || {};
  const portfolio = state.data?.portfolio || {};
  const recommendations = state.data?.recommendations || [];
  const univ = meta.universe_size || 0;
  const fundAvail = meta.fundamentals_available ?? meta.dcf_coverage ?? 0;
  const covPct = univ > 0 ? ((fundAvail / univ) * 100).toFixed(2) : "0.00";
  const scanned = meta.scanned_count || 0;
  const dcfComp = meta.dcf_computed ?? 0;
  const breadth = market.breadth == null ? null : Number(market.breadth);
  const coverage = meta.coverage || {};
  const scanStats = meta.scan_stats || {};

  safeRun("Overview KPIs", () => {
    document.getElementById("kpi-grid").innerHTML = `
    <div class="kpi-card">
      <div class="kpi-lbl">India VIX</div>
      <div class="kpi-val ${market.vix == null ? "dim" : market.vix > 18 ? "red" : market.vix > 15 ? "amber" : "green"}">${market.vix == null ? "Unavailable" : Number(market.vix).toFixed(1)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Market Breadth</div>
      <div class="kpi-val ${breadth == null ? "dim" : breadth >= 60 ? "green" : breadth >= 40 ? "amber" : "red"}">${breadth == null ? "Unavailable" : `${breadth.toFixed(1)}%`}</div>
      <div class="kpi-bar"><div style="width:${breadth == null ? 0 : Math.min(100, Math.max(0, breadth))}%"></div></div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Trend Regime</div>
      <div class="kpi-val cyan">${esc(market.trend)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Volatility</div>
      <div class="kpi-val ${String(market.volatility).includes("HIGH") ? "red" : "green"}">${esc(market.volatility)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Fundamentals Data</div>
      <div class="kpi-val">${fundAvail.toLocaleString()} / ${univ.toLocaleString()} <span class="dim">(${covPct}%)</span></div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">DCF Computed</div>
      <div class="kpi-val">${dcfComp.toLocaleString()} / ${scanned.toLocaleString()}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Stocks Scanned</div>
      <div class="kpi-val">${scanned.toLocaleString()} / ${univ.toLocaleString()}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Analytical Coverage</div>
      <div class="kpi-val">ML ${Number(coverage.ml ?? 0).toLocaleString()} | DCF ${Number(coverage.dcf ?? 0).toLocaleString()}</div>
      <div class="dim">Technical ${Number(coverage.technical ?? 0).toLocaleString()}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-lbl">Scan Status</div>
      <div class="kpi-val">Processed ${Number(scanStats.processed ?? scanned).toLocaleString()}</div>
      <div class="dim">Partial ${Number(scanStats.partial ?? 0).toLocaleString()} | Failed ${Number(scanStats.failed ?? 0).toLocaleString()}</div>
    </div>
  `;
  }, "kpi-grid");

  safeRun("Portfolio Stats", () => {
    document.getElementById("portfolio-stats").innerHTML = `
    <div class="stat-row"><span class="dim">Capital</span><strong>${fmtCur(portfolio.capital)}</strong></div>
    <div class="stat-row"><span class="dim">Long Deployed</span><strong class="green">${fmtCur(portfolio.long_deployed)}</strong></div>
    <div class="stat-row"><span class="dim">Short Deployed</span><strong class="red">${fmtCur(portfolio.short_deployed)}</strong></div>
    <div class="stat-row"><span class="dim">Remaining Cash</span><strong class="cyan">${fmtCur(portfolio.remaining)}</strong></div>
    <div class="stat-row"><span class="dim">Positions</span><strong><span class="green">${portfolio.longs} Longs</span> | <span class="red">${portfolio.shorts} Shorts</span></strong></div>
    <div class="stat-row"><span class="dim">Edge Score</span><strong class="amber">${Number(portfolio.edge_score ?? 0).toFixed(1)}%</strong></div>
  `;
  }, "portfolio-stats");

  const donutCanvas = document.getElementById("portfolio-donut");
  const donutFb = document.getElementById("donut-fallback");
  if (typeof window.Chart !== "undefined") {
    donutFb.classList.add("hidden");
    if (state.donutChart) state.donutChart.destroy();
    state.donutChart = new window.Chart(donutCanvas, {
      type: "doughnut",
      data: {
        labels: ["Long", "Short", "Cash"],
        datasets: [{
          data: [portfolio.long_deployed, portfolio.short_deployed, portfolio.remaining],
          backgroundColor: ["#00d26a", "#ff3b3b", "#2a3140"],
          borderColor: "#0a0a0a",
          borderWidth: 2,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "65%",
        plugins: { legend: { position: "bottom", labels: { color: "#e6e8ec", font: { size: 10 } } } },
      },
    });
  } else {
    donutCanvas.classList.add("hidden");
    donutFb.classList.remove("hidden");
    donutFb.textContent = "Chart.js unavailable.";
  }

  const tbody = document.querySelector("#recs-table tbody");
  tbody.innerHTML = (recommendations || [])
    .map((r, i) => {
      const actCls = r.action === "BUY" ? "green" : "red";
      const exitTxt =
        r.exit_rule === "TRAIL"
          ? `TRAIL arms ${r.action === "BUY" ? ">" : "<"} ${fmtCur(r.trailing_stop_activation)}`
          : `FIXED TP ${fmtCur(r.take_profit ?? r.exit_level)}`;
      return `<tr data-sym="${esc(r.symbol)}">
        <td class="num dim">${i + 1}</td>
        <td class="${actCls}"><strong>${esc(r.action)}</strong></td>
        <td><span class="sym-link">${esc(r.symbol)}</span></td>
        <td class="num">${r.qty}</td>
        <td>${esc(r.entry_type || "MARKET")} @ ${fmtCur(r.entry_price ?? r.price)}</td>
        <td class="${r.exit_rule === "TRAIL" ? "cyan" : "amber"}">${exitTxt}</td>
        <td class="num red">${fmtCur(r.stop_loss)}</td>
        <td class="num"><strong>${fmtScore(r.strength)}</strong></td>
        <td class="dim">${esc(r.reason)}</td>
      </tr>`;
    })
    .join("");
  tbody.querySelectorAll("tr").forEach((tr) => tr.addEventListener("click", () => openDetail(tr.dataset.sym)));

  renderNiftyChart();
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function formatNiftyTick(time) {
  if (typeof time === "string") {
    const parts = time.split("-");
    if (parts.length === 3) {
      const m = MONTHS[parseInt(parts[1], 10) - 1] || parts[1];
      return `${parts[2]} ${m}`;
    }
    return time;
  }
  if (time && typeof time === "object" && "month" in time) {
    const m = MONTHS[(time.month || 1) - 1] || "";
    return time.day ? `${String(time.day).padStart(2, "0")} ${m}` : `${m} '${String(time.year).slice(-2)}`;
  }
  return String(time);
}

async function renderNiftyChart() {
  const container = document.getElementById("nifty-chart");
  const fb = document.getElementById("nifty-fallback");
  if (typeof window.LightweightCharts === "undefined") {
    fb.classList.remove("hidden");
    fb.textContent = "TradingView Lightweight Charts CDN unavailable.";
    return;
  }
  try {
    const p = await fetchJson("data/prices/%5ENSEI.json");
    container.innerHTML = "";
    const lastDate = p.dates?.[p.dates.length - 1];
    const chart = window.LightweightCharts.createChart(container, {
      layout: { background: { color: "#111317" }, textColor: "#9aa2b1" },
      grid: { vertLines: { color: "#1c2029" }, horzLines: { color: "#1c2029" } },
      width: container.clientWidth || 600,
      height: 240,
      timeScale: {
        borderColor: "#262a34",
        tickMarkFormatter: (time, tickMarkType) => {
          if (typeof time === "string" && time === lastDate) return formatNiftyTick(time);
          if (typeof time === "string") {
            const [, mm, dd] = time.split("-");
            const m = MONTHS[parseInt(mm, 10) - 1] || mm;
            return tickMarkType <= 1 ? m : `${dd} ${m}`;
          }
          return formatNiftyTick(time);
        },
      },
      localization: { timeFormatter: formatNiftyTick },
      rightPriceScale: { borderColor: "#262a34" },
    });
    const line = chart.addAreaSeries({
      lineColor: "#ff9f1a",
      topColor: "rgba(255, 159, 26, 0.28)",
      bottomColor: "rgba(255, 159, 26, 0.0)",
      lineWidth: 2,
    });
    line.setData(p.dates.map((d, idx) => ({ time: d, value: p.close[idx] })).filter((x) => x.value != null));
    chart.timeScale().fitContent();
    state.niftyChart = chart;
  } catch {
    fb.classList.remove("hidden");
    fb.textContent = "Nifty 50 (^NSEI.json) price history not exported yet.";
  }
}

function updateSortHeaders() {
  document.querySelectorAll("#signals-table th[data-sort]").forEach((th) => {
    const base = th.dataset.label || th.textContent.replace(/ [▲▼]$/, "");
    th.dataset.label = base;
    if (th.dataset.sort === state.sortKey) {
      th.classList.add("sort-active");
      th.textContent = `${base} ${state.sortAsc ? "▲" : "▼"}`;
    } else {
      th.classList.remove("sort-active");
      th.textContent = base;
    }
  });
}

function renderSignals() {
  document.getElementById("cnt-under").textContent = getBucketList("undervalued").length;
  document.getElementById("cnt-fair-comp").textContent = getBucketList("fair_value_computed").length;
  document.getElementById("cnt-no-dcf").textContent = getBucketList("no_dcf").length;
  document.getElementById("cnt-over").textContent = getBucketList("overvalued").length;

  let list = [...getBucketList(state.activeBucket)];
  if (state.activeFilter === "BUY") list = list.filter((s) => s.action === "BUY");
  else if (state.activeFilter === "SELL") list = list.filter((s) => s.action === "SELL");
  else if (state.activeFilter === "FUNDED") list = list.filter((s) => s.funded);
  else if (state.activeFilter === "UNFUNDED") list = list.filter((s) => !s.funded);

  const q = state.searchQuery.trim().toLowerCase();
  if (q) {
    list = list.filter(
      (s) => s.symbol.toLowerCase().includes(q) || String(s.company || "").toLowerCase().includes(q)
    );
  }

  const key = state.sortKey;
  const dir = state.sortAsc ? 1 : -1;
  list.sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    if (typeof va === "string") return va.localeCompare(String(vb)) * dir;
    if (typeof va === "boolean") return (Number(va) - Number(vb)) * dir;
    return (Number(va) - Number(vb)) * dir;
  });

  updateSortHeaders();
  const shown = list.slice(0, 250);
  document.getElementById("signals-count-note").textContent = `Showing ${shown.length} of ${list.length}`;

  const tbody = document.querySelector("#signals-table tbody");
  if (shown.length === 0) {
    const tabName = TAB_LABELS[state.activeBucket] || state.activeBucket;
    const filterNote = state.activeFilter !== "ALL" ? `${state.activeFilter} ` : "";
    const searchNote = q ? ` matching "${esc(state.searchQuery)}"` : "";
    tbody.innerHTML = `<tr><td colspan="11" class="empty-cell">No ${filterNote}signals in ${esc(tabName)}${searchNote}</td></tr>`;
    return;
  }

  tbody.innerHTML = shown
    .map((s) => {
      const actCls = s.action === "BUY" ? "green" : s.action === "SELL" ? "red" : "amber";
      let dcfCell;
      if (s.dcf_state === "negative_equity") {
        dcfCell = `<span class="red">neg. equity</span><span class="tag-neg">negative equity value</span>`;
      } else if (!s.dcf_applicable || s.dcf_state === "not_applicable" || s.upside_to_dcf == null) {
        dcfCell = `<span class="dim">n/a</span><span class="tag-na">DCF not applicable</span>`;
      } else {
        dcfCell = `<span class="${s.upside_to_dcf >= 0 ? "green" : "red"}" title="Margin of safety: ${fmtPct(s.margin_of_safety)}">${fmtPct(s.upside_to_dcf)}</span>`;
      }
      const mlCls = s.ml_dir === "UP" ? "green" : s.ml_dir === "DOWN" ? "red" : "amber";
      const smCls = s.sm === "Accumulation" ? "green" : s.sm === "Distribution" ? "red" : "dim";
      const fundedCell = s.funded
        ? `<span class="funded-dot" title="Funded: qty ${s.qty}">●</span>${s.funded_note ? `<span class="tag-na">${esc(s.funded_note)}</span>` : ""}`
        : s.unfunded_reason
          ? `<span class="tag-na" title="${esc(s.unfunded_reason)}">${esc(s.unfunded_reason)}</span>`
          : `<span class="dim">--</span>`;

      return `<tr data-sym="${esc(s.symbol)}">
        <td><span class="sym-link">${esc(s.symbol)}</span></td>
        <td class="dim">${esc(s.company || s.symbol)}</td>
        <td class="${actCls}"><strong>${esc(s.action)}</strong></td>
        <td class="num">${fmtCur(s.price)}</td>
        <td class="num"><strong>${fmtScore(s.strength)}</strong></td>
        <td class="num">${dcfCell}</td>
        <td class="${mlCls}">${esc(s.ml_dir)} ${((s.ml_conf || 0) * 100).toFixed(0)}%</td>
        <td class="${smCls}">${esc(s.sm)}</td>
        <td class="num">${s.rvol == null ? "N/A" : `${Number(s.rvol).toFixed(1)}x`}</td>
        <td class="dim">${esc(s.exit_rule)}</td>
        <td class="ctr">${fundedCell}</td>
      </tr>`;
    })
    .join("");
  tbody.querySelectorAll("tr[data-sym]").forEach((tr) => tr.addEventListener("click", () => openDetail(tr.dataset.sym)));
}

function renderPositions() {
  const all = state.data.positions || [];
  const longs = all.filter((p) => p.side === "LONG");
  const shorts = all.filter((p) => p.side === "SHORT");

  const fillPosTable = (tableId, badgeId, rows, cls) => {
    const totalAlloc = rows.reduce((acc, p) => acc + Number(p.allocation || 0), 0);
    const totalPct = rows.reduce((acc, p) => acc + Number(p.pct_capital || 0), 0);
    document.getElementById(badgeId).textContent = `(${rows.length})`;

    const tbl = document.getElementById(tableId);
    const tbody = tbl.querySelector("tbody");
    tbody.innerHTML = rows.length
      ? rows
          .map(
            (p) => `<tr data-sym="${esc(p.symbol)}">
              <td><span class="sym-link">${esc(p.symbol)}</span></td>
              <td class="${cls}"><strong>${esc(p.side)}</strong></td>
              <td class="num">${p.qty}</td>
              <td class="num">${fmtCur(p.cmp)}</td>
              <td class="num">${fmtCur(p.allocation)}</td>
              <td class="num"><span class="alloc-bar-bg"><span class="alloc-bar-fill" style="display:block;width:${Math.min(100, (p.pct_capital || 0) * 6)}%"></span></span>${Number(p.pct_capital || 0).toFixed(2)}%${Number(p.pct_capital || 0) < 1.0 ? '<span class="tag-na">tail</span>' : ''}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="dim ctr">No positions</td></tr>`;

    tbl.querySelector("tfoot").innerHTML = `<tr>
      <td>TOTAL</td><td></td><td></td><td></td>
      <td class="num">${fmtCur(totalAlloc)}</td>
      <td class="num">${totalPct.toFixed(2)}%</td>
    </tr>`;
    tbody.querySelectorAll("tr[data-sym]").forEach((tr) => tr.addEventListener("click", () => openDetail(tr.dataset.sym)));
  };

  fillPosTable("long-pos-table", "long-total-badge", longs, "green");
  fillPosTable("short-pos-table", "short-total-badge", shorts, "red");
}

function downloadPositionsCsv() {
  const rows = state.data?.positions || [];
  const header = ["Symbol", "Company", "Exchange", "Side", "Qty", "CMP", "Allocation", "Pct_Capital"];
  const lines = [header.join(",")].concat(
    rows.map((p) =>
      [p.symbol, `"${String(p.company || "").replace(/"/g, '""')}"`, p.exchange, p.side, p.qty, p.cmp, p.allocation, p.pct_capital].join(",")
    )
  );
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "positions.csv";
  a.click();
}

function renderVolume() {
  const list = state.data.volume_pulse || [];
  const tbody = document.querySelector("#volume-table tbody");
  tbody.innerHTML = list
    .map((v) => {
      const dirTxt = v.price_up === true ? "UP" : v.price_up === false ? "DOWN" : "FLAT";
      const cls = v.status === "High Volume" && v.price_up === true ? "green" : v.status === "High Volume" && v.price_up === false ? "red" : "dim";
      return `<tr data-sym="${esc(v.symbol)}">
        <td><span class="sym-link">${esc(v.symbol)}</span></td>
        <td class="dim">${esc(v.company || v.symbol)}</td>
        <td class="num">${fmtVolume(v.volume)}</td>
        <td class="num ${cls}"><strong>${v.rvol == null ? "N/A" : `${Number(v.rvol).toFixed(1)}x`}</strong></td>
        <td class="${cls}">${esc(v.status || "N/A")}</td>
        <td class="${cls}">${dirTxt}</td>
      </tr>`;
    })
    .join("");
  tbody.querySelectorAll("tr").forEach((tr) => tr.addEventListener("click", () => openDetail(tr.dataset.sym)));
}

function renderVolumeChart() {
  const list = state.data?.volume_pulse || [];
  const canvas = document.getElementById("volume-chart");
  const fb = document.getElementById("volume-fallback");
  if (typeof window.Chart === "undefined") {
    canvas.classList.add("hidden");
    fb.classList.remove("hidden");
    fb.textContent = "Chart.js CDN unavailable.";
    return;
  }
  if (state.volumeChart) state.volumeChart.destroy();
  state.volumeChart = new window.Chart(canvas, {
    type: "bar",
    data: {
      labels: list.map((v) => v.symbol),
      datasets: [{
        label: "RVOL",
        data: list.map((v) => v.rvol),
        backgroundColor: list.map((v) =>
          v.status === "High Volume" && v.price_up === true ? "#00d26a"
          : v.status === "High Volume" && v.price_up === false ? "#ff3b3b"
          : "#ff9f1a"
        ),
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: "#9aa2b1" }, grid: { color: "#1c2029" } },
        y: { ticks: { color: "#e6e8ec", font: { size: 10 } }, grid: { display: false } },
      },
    },
  });
}

async function openDetail(symbol) {
  const found = findSignalOrRec(symbol);
  const sym = found?.sig?.symbol || found?.rec?.symbol || found?.pos?.symbol || symbol.toUpperCase();
  const sig = found?.sig;
  const rec = found?.rec;
  const pos = found?.pos;
  const stock = found?.stock;
  const metaSrc = sig || rec || pos || stock || {};

  const drawer = document.getElementById("detail-drawer");
  drawer.classList.remove("hidden");
  drawer.setAttribute("aria-hidden", "false");

  document.getElementById("detail-symbol").textContent = sym;
  document.getElementById("detail-company").textContent = metaSrc.company || "";
  document.getElementById("detail-exch").textContent = metaSrc.exchange || (sym.endsWith(".BO") ? "BSE" : "NSE");

  let priceJson = null;
  try {
    priceJson = await fetchJson(`data/prices/${encodeURIComponent(sym)}.json`);
  } catch {
    priceJson = null;
  }

  const lastClose = priceJson?.close?.length ? priceJson.close[priceJson.close.length - 1] : null;
  const displayPrice = sig?.price ?? rec?.cmp ?? pos?.cmp ?? lastClose;

  // C9: Colour each engine contribution by sign (green > 0, red < 0, grey = 0)
  const comp = sig?.components || rec?.components || {};
  const parts = [
    { key: "ML", val: Number(comp.ml || 0) },
    { key: "DCF", val: Number(comp.dcf || 0) },
    { key: "Regime", val: Number(comp.regime || 0) },
    { key: "SM", val: Number(comp.smart_money || 0) },
    { key: "Vol", val: Number(comp.volume || 0) },
  ];
  const segColor = (v) => (v > 0 ? "#00d26a" : v < 0 ? "#ff3b3b" : "#5a6270");
  const totalAbs = parts.reduce((a, p) => a + Math.abs(p.val), 0) || 1;
  document.getElementById("detail-score-bar").innerHTML = `
    <div class="score-stacked">
      ${parts.map((p) => {
        const w = (Math.abs(p.val) / totalAbs) * 100;
        return w > 0 ? `<div class="score-seg" style="width:${w.toFixed(1)}%;background:${segColor(p.val)}" title="${p.key}: ${p.val >= 0 ? "+" : ""}${p.val.toFixed(1)}">${w >= 9 ? p.key : ""}</div>` : "";
      }).join("")}
    </div>
  `;
  document.getElementById("detail-votes").innerHTML = parts
    .map((p) => `<span class="vote-chip" style="border-color:${segColor(p.val)}">${p.key}: <strong class="${p.val > 0 ? "green" : p.val < 0 ? "red" : "dim"}">${p.val >= 0 ? "+" : ""}${p.val.toFixed(1)}</strong></span>`)
    .join("");
  document.getElementById("detail-reason").textContent = rec?.reason || `Signal: ${metaSrc.action || "N/A"} (${fmtScore(metaSrc.strength)}) | Rank: #${sig?.rank ?? "--"}`;

  // DCF & execution block (C6 tags)
  const dcfState = sig?.dcf_state || (sig?.dcf_applicable ? "computed" : "not_applicable");
  const upside = sig?.upside_to_dcf ?? rec?.upside_to_dcf;
  const mos = sig?.margin_of_safety ?? rec?.margin_of_safety;
  const iv = sig?.intrinsic_value ?? rec?.intrinsic_value;

  let dcfValHtml;
  if (dcfState === "negative_equity") {
    dcfValHtml = `<span class="red">neg. equity</span> <span class="tag-neg">negative equity</span>`;
  } else if (dcfState === "not_applicable" || upside == null) {
    dcfValHtml = `<span class="dim">n/a</span> <span class="tag-na">DCF n/a</span>`;
  } else {
    dcfValHtml = `<strong class="${upside >= 0 ? "green" : "red"}" title="Margin of safety: ${fmtPct(mos)}">${fmtPct(upside)}</strong>`;
  }

  const isFunded = Boolean(sig?.funded || pos?.qty > 0 || rec?.funded);
  const entryType = rec?.entry_type ?? pos?.entry_type ?? sig?.entry_type;
  const entryVal = rec?.entry_price ?? pos?.entry_price ?? sig?.entry_price;
  const slVal = rec?.stop_loss ?? pos?.stop_loss ?? sig?.stop_loss;
  const trailActivation = rec?.trailing_stop_activation ?? pos?.trailing_stop_activation ?? sig?.trailing_stop_activation;
  const trailingStop = rec?.trailing_stop ?? pos?.trailing_stop ?? sig?.trailing_stop;
  const takeProfit = rec?.take_profit ?? pos?.take_profit ?? sig?.take_profit ?? rec?.exit_level ?? pos?.exit_level ?? sig?.exit_level;
  const exitRule = rec?.exit_rule ?? pos?.exit_rule ?? sig?.exit_rule;
  const volumeVal = sig?.volume ?? rec?.volume ?? stock?.volume;
  const rvolVal = sig?.rvol ?? rec?.rvol ?? stock?.rvol;
  const volumeStatus = sig?.vol_status ?? rec?.vol_status ?? stock?.vol_status;
  const fundingHtml = sig?.funded
    ? `<strong class="green">FUNDED (qty ${sig.qty})</strong>${sig.funded_note ? ` <span class="tag-na">${esc(sig.funded_note)}</span>` : ""}`
    : `<span class="tag-na">${esc(sig?.unfunded_reason || "Unfunded")}</span>`;

  const entryHtml = entryVal != null
    ? isFunded
      ? `<strong>${esc(entryType || "MKT")} @ ${fmtCur(entryVal)}</strong>`
      : `<span>if funded: ${esc(entryType || "MKT")} @ ${fmtCur(entryVal)}</span> <span class="tag-na">hypothetical (unfunded)</span>`
    : `<span class="dim">--</span>`;

  document.getElementById("detail-dcf-block").innerHTML = `
    <div class="stat-row"><span class="dim">Last Close / Price</span><strong>${fmtCur(displayPrice)}</strong></div>
    <div class="stat-row"><span class="dim">Intrinsic Value</span><strong>${dcfState === "computed" && iv != null ? fmtCur(iv) : dcfState === "negative_equity" ? "neg. equity" : "n/a"}</strong></div>
    <div class="stat-row"><span class="dim">DCF% (Upside)</span><span>${dcfValHtml}</span></div>
    <div class="stat-row"><span class="dim">DCF Bucket</span><strong>${esc(sig?.dcf_status ?? rec?.dcf_status ?? "N/A")}</strong></div>
    <div class="stat-row"><span class="dim">Allocation Status</span><span>${fundingHtml}</span></div>
    <div class="stat-row"><span class="dim">Entry</span><span>${entryHtml}</span></div>
    <div class="stat-row"><span class="dim">Stop Loss</span><strong class="red">${slVal != null ? fmtCur(slVal) : "N/A"}</strong></div>
    <div class="stat-row"><span class="dim">Volume</span><strong>${fmtVolume(volumeVal)}</strong></div>
    <div class="stat-row"><span class="dim">Relative Volume</span><strong>${rvolVal != null ? `${Number(rvolVal).toFixed(2)}x` : "N/A"}</strong></div>
    <div class="stat-row"><span class="dim">Volume Signal</span><strong>${esc(volumeStatus || "N/A")}</strong></div>
    <div class="stat-row"><span class="dim">Trailing Stop Activation (1R)</span><strong class="cyan">${exitRule === "TRAIL" && trailActivation != null ? fmtCur(trailActivation) : "N/A"}</strong></div>
    <div class="stat-row"><span class="dim">Trailing Stop</span><strong class="cyan">${trailingStop != null ? fmtCur(trailingStop) : "N/A"}</strong></div>
    <div class="stat-row"><span class="dim">Take Profit (2.5R)</span><strong class="green">${takeProfit != null ? fmtCur(takeProfit) : "N/A"}</strong></div>
  `;

  const candleBox = document.getElementById("detail-candle");
  const rsiBox = document.getElementById("detail-rsi");
  const fb = document.getElementById("detail-chart-fallback");
  candleBox.innerHTML = "";
  rsiBox.innerHTML = "";
  if (typeof window.LightweightCharts === "undefined" || !priceJson) {
    fb.classList.remove("hidden");
    fb.textContent = !priceJson ? `Price history is unavailable for ${sym}.` : "Lightweight Charts CDN unavailable.";
    return;
  }
  fb.classList.add("hidden");

  const lastDate = priceJson.dates?.[priceJson.dates.length - 1];
  const detailTimeScale = {
    borderColor: "#262a34",
    tickMarkFormatter: (time, tickMarkType) => {
      if (typeof time === "string" && time === lastDate) return formatNiftyTick(time);
      if (typeof time === "string") {
        const [, mm, dd] = time.split("-");
        const m = MONTHS[parseInt(mm, 10) - 1] || mm;
        return tickMarkType <= 1 ? m : `${dd} ${m}`;
      }
      return formatNiftyTick(time);
    },
  };

  const cChart = window.LightweightCharts.createChart(candleBox, {
    layout: { background: { color: "#111317" }, textColor: "#9aa2b1" },
    grid: { vertLines: { color: "#1c2029" }, horzLines: { color: "#1c2029" } },
    width: candleBox.clientWidth || 780,
    height: 280,
    timeScale: detailTimeScale,
    localization: { timeFormatter: formatNiftyTick },
  });
  const candles = cChart.addCandlestickSeries({
    upColor: "#00d26a", downColor: "#ff3b3b", borderVisible: false, wickUpColor: "#00d26a", wickDownColor: "#ff3b3b",
  });
  candles.setData(
    priceJson.dates.map((d, i) => ({
      time: d, open: priceJson.open[i], high: priceJson.high[i], low: priceJson.low[i], close: priceJson.close[i],
    }))
  );
  const sma20 = cChart.addLineSeries({ color: "#00e5ff", lineWidth: 1 });
  sma20.setData(priceJson.dates.map((d, i) => ({ time: d, value: priceJson.sma20[i] })).filter((x) => x.value != null));
  const sma50 = cChart.addLineSeries({ color: "#ff9f1a", lineWidth: 1 });
  sma50.setData(priceJson.dates.map((d, i) => ({ time: d, value: priceJson.sma50[i] })).filter((x) => x.value != null));

  const volSeries = cChart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "" });
  volSeries.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  volSeries.setData(
    priceJson.dates.map((d, i) => ({
      time: d,
      value: priceJson.volume[i],
      color: priceJson.close[i] >= priceJson.open[i] ? "rgba(0,210,106,0.3)" : "rgba(255,59,59,0.3)",
    }))
  );

  const lineStyle = isFunded ? 0 : 2;
  if (entryVal != null) candles.createPriceLine({ price: Number(entryVal), color: "#00e5ff", lineStyle, lineWidth: 1, title: isFunded ? "ENTRY" : "IF FUNDED" });
  if (slVal != null) candles.createPriceLine({ price: Number(slVal), color: "#ff3b3b", lineStyle, lineWidth: 1, title: "SL" });
  if (exitRule === "TRAIL" && trailActivation != null) candles.createPriceLine({ price: Number(trailActivation), color: "#00e5ff", lineStyle, lineWidth: 1, title: "TRAIL 1R" });
  if (takeProfit != null) candles.createPriceLine({ price: Number(takeProfit), color: "#00d26a", lineStyle, lineWidth: 1, title: "TP 2.5R" });
  cChart.timeScale().fitContent();

  const rChart = window.LightweightCharts.createChart(rsiBox, {
    layout: { background: { color: "#111317" }, textColor: "#9aa2b1" },
    grid: { vertLines: { color: "#1c2029" }, horzLines: { color: "#1c2029" } },
    width: rsiBox.clientWidth || 780,
    height: 120,
    timeScale: detailTimeScale,
    localization: { timeFormatter: formatNiftyTick },
  });
  const rsiLine = rChart.addLineSeries({ color: "#ff9f1a", lineWidth: 1 });
  rsiLine.setData(priceJson.dates.map((d, i) => ({ time: d, value: priceJson.rsi14[i] })).filter((x) => x.value != null));
  rsiLine.createPriceLine({ price: 70, color: "#ff3b3b", lineStyle: 2, lineWidth: 1, title: "70" });
  rsiLine.createPriceLine({ price: 30, color: "#00d26a", lineStyle: 2, lineWidth: 1, title: "30" });
  rChart.timeScale().fitContent();

  let syncing = false;
  cChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    if (syncing || !range) return;
    syncing = true;
    rChart.timeScale().setVisibleLogicalRange(range);
    syncing = false;
  });
  rChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    if (syncing || !range) return;
    syncing = true;
    cChart.timeScale().setVisibleLogicalRange(range);
    syncing = false;
  });
}

function closeDetail() {
  const drawer = document.getElementById("detail-drawer");
  drawer.classList.add("hidden");
  drawer.setAttribute("aria-hidden", "true");
}

function bindEvents() {
  document.querySelectorAll(".fn-btn").forEach((btn) =>
    btn.addEventListener("click", () => switchView(btn.dataset.view))
  );
  document.querySelectorAll("#bucket-tabs .tab-btn").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.activeBucket = btn.dataset.bucket;
      document.querySelectorAll("#bucket-tabs .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderSignals();
    })
  );
  document.querySelectorAll("#signal-filters .chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      state.activeFilter = chip.dataset.filter;
      document.querySelectorAll("#signal-filters .chip").forEach((c) => c.classList.toggle("active", c === chip));
      renderSignals();
    })
  );
  document.getElementById("signal-search").addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    renderSignals();
  });
  ["all-stocks-search", "all-stocks-action", "all-stocks-status"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", renderAllStocks);
    document.getElementById(id)?.addEventListener("change", renderAllStocks);
  });
  document.querySelectorAll("#signals-table th[data-sort]").forEach((th) =>
    th.addEventListener("click", () => {
      const k = th.dataset.sort;
      if (state.sortKey === k) state.sortAsc = !state.sortAsc;
      else {
        state.sortKey = k;
        state.sortAsc = k === "symbol" || k === "company";
      }
      renderSignals();
    })
  );
  document.getElementById("download-csv-btn").addEventListener("click", downloadPositionsCsv);
  document.getElementById("detail-close").addEventListener("click", closeDetail);

  const cmd = document.getElementById("cmd-input");
  const dd = document.getElementById("cmd-dropdown");

  const closeAutocomplete = () => {
    state.acIndex = -1;
    state.acItems = [];
    dd?.classList.add("hidden");
  };

  const renderAutocomplete = (query) => {
    if (!dd) return;
    const q = query.trim().toLowerCase();
    if (!q) {
      closeAutocomplete();
      return;
    }
    const seen = new Set();
    const matches = [];
    for (const s of allSignalsFlat()) {
      if (seen.has(s.symbol)) continue;
      if (s.symbol.toLowerCase().includes(q) || String(s.company || "").toLowerCase().includes(q)) {
        seen.add(s.symbol);
        matches.push(s);
        if (matches.length >= 8) break;
      }
    }
    state.acItems = matches;
    state.acIndex = matches.length ? 0 : -1;
    if (!matches.length) {
      closeAutocomplete();
      return;
    }
    dd.innerHTML = matches
      .map(
        (m, idx) => `<div class="cmd-item${idx === state.acIndex ? " active" : ""}" data-sym="${esc(m.symbol)}">
          <span class="cmd-item-sym">${esc(m.symbol)}</span>
          <span class="cmd-item-comp">${esc(m.company || "")}</span>
        </div>`
      )
      .join("");
    dd.classList.remove("hidden");
    dd.querySelectorAll(".cmd-item").forEach((el) => {
      el.addEventListener("mousedown", (ev) => {
        ev.preventDefault();
        cmd.value = el.dataset.sym;
        closeAutocomplete();
        openDetail(el.dataset.sym);
      });
    });
  };

  cmd.addEventListener("input", (e) => renderAutocomplete(e.target.value));
  cmd.addEventListener("blur", () => setTimeout(closeAutocomplete, 120));
  cmd.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && state.acItems.length) {
      e.preventDefault();
      state.acIndex = (state.acIndex + 1) % state.acItems.length;
      dd.querySelectorAll(".cmd-item").forEach((el, i) => el.classList.toggle("active", i === state.acIndex));
    } else if (e.key === "ArrowUp" && state.acItems.length) {
      e.preventDefault();
      state.acIndex = (state.acIndex - 1 + state.acItems.length) % state.acItems.length;
      dd.querySelectorAll(".cmd-item").forEach((el, i) => el.classList.toggle("active", i === state.acIndex));
    } else if (e.key === "Escape") {
      closeAutocomplete();
    } else if (e.key === "Enter" && cmd.value.trim()) {
      const picked = state.acIndex >= 0 && state.acItems[state.acIndex] ? state.acItems[state.acIndex].symbol : cmd.value.trim();
      closeAutocomplete();
      openDetail(picked);
    }
  });

  document.addEventListener("keydown", (e) => {
    const map = { F1: "overview", F2: "signals", F3: "positions", F4: "volume", F5: "method" };
    if (map[e.key]) {
      e.preventDefault();
      switchView(map[e.key]);
    } else if (e.key === "/" && document.activeElement !== cmd && document.activeElement.tagName !== "INPUT") {
      e.preventDefault();
      cmd.focus();
    } else if (e.key === "Escape") {
      closeDetail();
    }
  });
}

function showBannerError(title, detail) {
  const banner = document.getElementById("missing-banner");
  if (!banner) return;
  const h2 = banner.querySelector("h2");
  const p = banner.querySelector("p");
  if (h2) h2.textContent = title;
  if (p) p.textContent = detail;
  banner.classList.remove("hidden");
}

function safeRun(label, fn, fallbackElId = null) {
  try {
    return fn();
  } catch (err) {
    console.error(`Render error in ${label}:`, err);
    if (fallbackElId) {
      const el = document.getElementById(fallbackElId);
      if (el) {
        el.innerHTML = `<div class="tag-na">Render error in ${esc(label)}: ${esc(err?.message || String(err))}</div>`;
      }
    }
    return null;
  }
}

async function init(url = `data/dashboard.json?v=${Date.now()}`) {
  let rawText;
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    rawText = await res.text();
  } catch (err) {
    console.error("Failed to fetch dashboard.json:", err);
    showBannerError("Dashboard Data Not Found", "Run python main.py first to generate web/data/dashboard.json.");
    return;
  }

  try {
    state.data = JSON.parse(rawText);
  } catch (err) {
    console.error("Invalid JSON in dashboard.json:", err);
    showBannerError("Invalid Dashboard Data", `dashboard.json is invalid: ${err?.message || String(err)}`);
    return;
  }

  document.getElementById("missing-banner")?.classList.add("hidden");
  safeRun("renderHeader", renderHeader);
  safeRun("renderOverview", renderOverview);
  safeRun("renderAllStocks", renderAllStocks);
  safeRun("renderSignals", renderSignals);
  safeRun("renderPositions", renderPositions);
  safeRun("renderVolume", renderVolume);

  try {
    const params = new URLSearchParams(window.location.search);
    const v = params.get("view");
    if (v) switchView(v);
    const b = params.get("bucket");
    if (b) {
      state.activeBucket = b;
      document.querySelectorAll("#bucket-tabs .tab-btn").forEach((btn) =>
        btn.classList.toggle("active", btn.dataset.bucket === b)
      );
      safeRun("renderSignals", renderSignals);
    }
    const f = params.get("filter");
    if (f) {
      state.activeFilter = f;
      document.querySelectorAll("#signal-filters .chip").forEach((c) =>
        c.classList.toggle("active", c.dataset.filter === f)
      );
      safeRun("renderSignals", renderSignals);
    }
    const det = params.get("detail");
    if (det) openDetail(det);
    const acQuery = params.get("ac");
    if (acQuery) {
      const cmd = document.getElementById("cmd-input");
      if (cmd) {
        cmd.value = acQuery;
        cmd.dispatchEvent(new Event("input"));
      }
    }
    if (params.get("scroll") === "bottom") {
      setTimeout(() => window.scrollTo(0, document.body.scrollHeight), 150);
    }
  } catch (err) {
    console.error("Render error in URL params:", err);
  }
}

window.addEventListener("DOMContentLoaded", () => {
  updateIstClock();
  setInterval(updateIstClock, 1000);
  checkCdns();
  bindEvents();
  document.getElementById("load-sample-btn")?.addEventListener("click", () => init("data/sample_dashboard.json"));
  init();
});
