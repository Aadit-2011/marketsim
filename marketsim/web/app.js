(() => {
  const $ = (id) => document.getElementById(id);
  const C = window.MSCharts;
  const SYMS = ["SPY", "NVDA", "AAPL", "TSLA", "JPM", "LMT", "GOLD", "OIL", "TLT", "BTC"];
  let state = null, ws = null, currentView = "overview", presetsRendered = false, scensRendered = false;
  let depthMode = false, hoverIdx = null, hoverY = null, zoomCount = 0;
  let wireFilter = "ALL", wireQuery = "", prevPrices = {}, pendingPreview = null, selectedCausalId = null;

  const esc = (s) => String(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const fmtPnl = (n) => `${n > 0 ? "+" : n < 0 ? "-" : ""}$${Math.abs(n || 0).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  const fmtUsdM = (n) => `${n < 0 ? "-" : ""}$${Math.abs(n || 0).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}M`;
  const BANK_NAMES = { bank_1: "First National", bank_2: "Apex Commercial", bank_3: "Mercantile Trust" };
  const VIEW_LABELS = { overview: "Overview", markets: "Markets", companies: "Companies", economy: "Economy", banks: "Banks & CB", agents: "Agents", newsroom: "Newsroom", timelines: "Timelines", causality: "Causality", lab: "Lab" };

  async function reqJson(url, body = null, method = "POST") {
    try {
      const opts = { method };
      if (body !== null && method !== "GET") {
        opts.headers = { "Content-Type": "application/json" };
        opts.body = JSON.stringify(body);
      }
      const res = await fetch(url, opts);
      return { ok: res.ok, data: await res.json().catch(() => ({})) };
    } catch { return { ok: false, data: { detail: "Network error" } }; }
  }

  function switchView(view) {
    currentView = view;
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
    $("sidenav").classList.remove("open");
    if (state) renderActiveView(state);
  }

  function selectAsset(sym, dte, tf) {
    const p = { select: sym };
    if (dte) p.dte = dte;
    if (tf) p.tf = tf;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(p));
    else reqJson(`/api/select/${sym}`);
  }

  function mergeFrame(msg) {
    if (msg.type !== "delta" || !state) return msg;
    const next = { ...state, ...msg };
    const prevSparks = Object.fromEntries((state.tickers || []).map((t) => [t.symbol, t.spark || []]));
    if (msg.tickers) {
      next.tickers = msg.tickers.map((t) => ({ ...t, spark: t.spark || [...(prevSparks[t.symbol] || []).slice(-17), t.price] }));
    }
    const prevCandles = [...(state.active?.candles || [])];
    const patch = msg.active_patch || {};
    for (const nc of patch.last_candles || []) {
      const idx = prevCandles.findIndex((c) => c.i === nc.i);
      if (idx >= 0) prevCandles[idx] = nc; else prevCandles.push(nc);
    }
    next.active = { ...state.active, ...patch, candles: prevCandles.slice(-150) };
    if (msg.tape) {
      const seen = new Set(msg.tape.map((x) => `${x.tick}-${x.symbol}-${x.price}-${x.qty}-${x.side}`));
      next.tape = [...msg.tape, ...(state.tape || []).filter((x) => !seen.has(`${x.tick}-${x.symbol}-${x.price}-${x.qty}-${x.side}`))].slice(0, 34);
    }
    if (msg.operator && state.operator?.trades?.length && (msg.operator.trades?.length || 0) <= 5) {
      const seenTr = new Set((msg.operator.trades || []).map((x) => `${x.tick}-${x.symbol}-${x.action}-${x.qty}-${x.price}`));
      next.operator = { ...msg.operator, trades: [...(msg.operator.trades || []), ...(state.operator.trades || []).filter((x) => !seenTr.has(`${x.tick}-${x.symbol}-${x.action}-${x.qty}-${x.price}`))].slice(0, 25) };
    }
    const seenP = new Set((msg.forum_top || []).map((x) => x.post_id));
    next.forum = [...(msg.forum_top || []), ...(state.forum || []).filter((x) => !seenP.has(x.post_id))].slice(0, 42);
    const seenE = new Set((msg.events_top || []).map((x) => x.event_id));
    next.events = [...(msg.events_top || []), ...(state.events || []).filter((x) => !seenE.has(x.event_id))].slice(0, 48);
    return next;
  }

  function connectWS() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => $("conn-dot").classList.add("live");
    ws.onclose = () => { $("conn-dot").classList.remove("live"); setTimeout(connectWS, 1200); };
    ws.onmessage = (ev) => {
      state = mergeFrame(JSON.parse(ev.data));
      renderShell(state);
      renderActiveView(state);
    };
  }

  function renderShell(s) {
    $("clk-day").textContent = `D${s.clock?.day || 1}`;
    $("clk-time").textContent = s.clock?.time_et || "09:30 ET";
    $("clk-phase").textContent = (s.clock?.phase || "OPEN").split(" ")[0];
    $("m-vix").textContent = (s.vix || 0).toFixed(1);
    $("m-vix").className = s.vix >= 30 ? "neg" : s.vix >= 22 ? "warn" : "pos";
    $("m-agents").textContent = s.total_agents || 0;
    $("m-liqs").textContent = s.total_liquidations || 0;
    $("m-fees").textContent = `$${(s.exchange_fees || 0).toFixed(0)}`;
    $("tape-hash").textContent = `#${s.tape_hash || "0000"}`;
    const sfcEl = $("m-sfc");
    if (sfcEl) {
      const bal = s.sfc_balanced !== false;
      sfcEl.textContent = bal ? "0.0¢" : `${s.sfc_sum_cents}¢`;
      sfcEl.className = bal ? "pos" : "neg";
    }
    const ec = s.economy;
    if (ec) {
      $("m-rate").textContent = `${ec.central_bank.policy_rate_pct.toFixed(2)}%`;
      const stressInd = (ec.indicators || []).find((i) => i.id === "stress");
      if (stressInd) $("m-stress").textContent = stressInd.value.split("/")[0];
    }
    const sb = $("scen-badge");
    sb.textContent = s.active_scenario || "";
    sb.classList.toggle("hidden", !s.active_scenario);
    $("btn-toggle").textContent = s.running ? "Pause" : "Resume";
    $("sel-speed").value = String(s.speed || 2);
    $("btn-csv").href = `/api/replay/csv/${s.selected}`;

    const llm = s.llm || {};
    const live = llm.enabled && llm.configured;
    $("llm-dot").className = live ? (llm.budget_paused || (llm.calls_err > llm.calls_ok && llm.last_error) ? "llm-dot err" : "llm-dot active") : "llm-dot";
    $("llm-label").textContent = !live ? "RULES" : llm.budget_paused ? "LLM · CAP" : llm.calls_err > 0 && llm.calls_ok === 0 ? `ERR ${llm.calls_err}` : `${llm.event_only ? "ECO" : "LLM"} · ${llm.calls_ok}`;
    $("llm-banner").classList.toggle("hidden", live);

    // Global 10-ticker sparkline strip
    $("ticker-strip").innerHTML = (s.tickers || []).map((t) => {
      const prev = prevPrices[t.symbol];
      const flash = prev !== undefined && t.price !== prev ? (t.price > prev ? "flash-up" : "flash-dn") : "";
      prevPrices[t.symbol] = t.price;
      const cls = t.change_pct > 0 ? "pos" : t.change_pct < 0 ? "neg" : "neutral";
      return `<div class="t-chip ${t.symbol === s.selected ? "selected" : ""} ${t.halted ? "halted" : ""} ${flash}" data-sym="${esc(t.symbol)}">
        <div class="t-top"><span class="t-sym">${esc(t.symbol)}</span>${C.sparkSvg(t.spark, t.change_pct >= 0)}</div>
        <div class="t-bot"><span>${C.fmtPx(t.price, t.symbol)}</span><span class="${cls}">${t.change_pct >= 0 ? "+" : ""}${t.change_pct.toFixed(1)}%</span></div>
      </div>`;
    }).join("");
    $("ticker-strip").querySelectorAll(".t-chip").forEach((el) => el.addEventListener("click", () => {
      selectAsset(el.dataset.sym);
      if (currentView === "overview") switchView("markets");
    }));
  }

  function renderActiveView(s) {
    if (currentView === "overview") renderOverview(s);
    else if (currentView === "markets") renderMarkets(s);
    else if (currentView === "companies") renderCompanies(s);
    else if (currentView === "economy") renderEconomy(s);
    else if (currentView === "banks") renderBanks(s);
    else if (currentView === "agents") renderAgents(s);
    else if (currentView === "newsroom") renderNewsroom(s);
    else if (currentView === "timelines") renderTimelines(s);
    else if (currentView === "causality") renderCausality(s);
    else if (currentView === "lab") renderLab(s);
  }

  function renderOverview(s) {
    const ec = s.economy;
    if (!ec) return;
    const spy = (s.tickers || []).find((t) => t.symbol === "SPY");
    const fails = ec.banks.filter((b) => b.failed).length;
    const rec = ec.indicators.find((i) => i.id === "recession")?.value || "12%";
    $("ov-title").textContent = `MarketSim — Day ${s.clock?.day || 1}, ${s.clock?.time_et || "09:30 ET"}`;
    $("ov-sub").textContent = `${s.total_agents} active agents · ${fails} failed banks · 90d recession probability ${rec} · Central Bank: ${ec.central_bank.regime.replace("_", " ")} (${ec.central_bank.policy_rate_pct.toFixed(2)}%).`;
    const picks = ["gdp_growth", "cpi", "unemp", "rate", "stress", "recession"];
    const kpiHtml = [
      `<div class="kpi-card"><span>SPY Index</span><b class="${(spy?.change_pct||0) >= 0 ? "pos" : "neg"}">${spy ? ((spy.change_pct>=0?"+":"")+spy.change_pct.toFixed(2)+"%") : "—"}</b></div>`,
      ...picks.slice(0, 5).map((id) => {
        const it = ec.indicators.find((x) => x.id === id) || { label: id, value: "—", tone: "neutral" };
        return `<div class="kpi-card"><span>${esc(it.label)}</span><b class="${it.tone}">${esc(it.value)}</b></div>`;
      }),
    ].join("");
    $("ov-kpis").innerHTML = kpiHtml;
    $("ov-banks").innerHTML = ec.banks.map((b) => {
      const cls = b.failed ? "bad" : b.confidence > 70 ? "good" : b.confidence > 45 ? "warn" : "bad";
      return `<div><div class="row-between mono tiny"><b>${esc(b.name)}</b><span class="${b.failed ? "neg" : ""}">${b.failed ? "FAILED" : `Cap ${b.capital_ratio_pct.toFixed(1)}% · Conf ${b.confidence.toFixed(0)}`}</span></div><div class="meter-bar"><div class="meter-fill ${cls}" style="width:${Math.min(100, b.confidence)}%"></div></div></div>`;
    }).join("");
    $("ov-companies").innerHTML = ec.companies.map((c) => {
      const bad = ["BB", "B", "CCC", "D"].includes(c.credit_rating) || c.bankrupt;
      return `<div class="co-m"><span>${esc(c.symbol)}</span><b class="${bad ? "neg" : (c.net_income_q_m >= 0 ? "pos" : "warn")}">${c.bankrupt ? "D" : esc(c.credit_rating)}</b><span class="tiny">${c.pe_ratio.toFixed(0)}x</span></div>`;
    }).join("");
    $("ov-indicators").innerHTML = ec.indicators.map((it) => `<div class="ind-tile"><span>${esc(it.label)}</span><b class="${it.tone}">${esc(it.value)}</b><small>${esc(it.group)}</small></div>`).join("");
    C.drawMacroChart && C.drawMacroChart($("macro-canvas"), ec.history);
  }

  function renderMarkets(s) {
    const a = s.active;
    $("active-sym").textContent = a.symbol;
    $("active-name").textContent = a.name;
    $("active-px").textContent = C.fmtPx(a.price, a.symbol);
    const ch = $("active-chg"); ch.textContent = `${a.change_pct >= 0 ? "+" : ""}${a.change_pct.toFixed(2)}%`;
    ch.className = `delta ${a.change_pct > 0 ? "pos" : a.change_pct < 0 ? "neg" : "neutral"}`;
    const rg = $("active-regime"); rg.textContent = a.regime;
    rg.className = `regime-pill ${a.regime === "FLASH CRASH" || a.regime === "HALTED" ? "regime-crash" : a.regime === "SHORT SQUEEZE" ? "regime-squeeze" : a.regime === "VOLATILE" ? "regime-volatile" : ""}`;
    $("a-iv").textContent = `${a.iv_pct.toFixed(0)}%`;
    $("a-gex").textContent = `${a.net_dealer_gamma >= 0 ? "+" : ""}${a.net_dealer_gamma.toFixed(1)}M`;
    $("a-vpin").textContent = (a.vpin || 0).toFixed(2);
    $("a-brw").textContent = `${(a.borrow_bps || 0).toFixed(0)}bp`;
    $("a-sprd").textContent = `${a.spread_bps.toFixed(0)}bp`;
    $("a-ofi").textContent = `${a.ofi >= 0 ? "+" : ""}${a.ofi.toFixed(2)}`;
    $("a-rsi").textContent = a.rsi.toFixed(0);
    $("chart-hash").textContent = `#${s.tape_hash}`;
    $("book-sym").textContent = a.symbol;
    $("halt-banner").classList.toggle("hidden", !a.halted);
    $("cons-fill").style.width = `${s.bull_consensus_pct}%`;
    $("m-cons").textContent = `${s.bull_consensus_pct}% B`;
    document.querySelectorAll(".dte-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.dte) === s.selected_dte));
    document.querySelectorAll(".tf-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.tf) === s.selected_tf));

    // Operator
    const op = s.operator;
    if (op) {
      $("op-cash").textContent = `$${(op.cash / 1000).toFixed(1)}k`;
      $("op-eq").textContent = `$${(op.equity / 1000).toFixed(1)}k`;
      const pEl = $("op-pnl"); pEl.textContent = `${fmtPnl(op.pnl)} (${op.pnl_pct >= 0 ? "+" : ""}${op.pnl_pct.toFixed(2)}%)`;
      pEl.className = `mono tiny ${op.pnl > 0 ? "pos" : op.pnl < 0 ? "neg" : "muted"}`;
      const chips = [];
      for (const [sym, q] of Object.entries(op.positions || {})) chips.push(`<span class="pos-chip ${q > 0 ? "pos" : "neg"}">${esc(sym)} ${q > 0 ? "+" : ""}${q}</span>`);
      for (const o of op.options || []) chips.push(`<span class="pos-chip">${o.qty}x ${esc(o.contract)}</span>`);
      $("op-positions").innerHTML = chips.join("") || `<span class="muted tiny">Flat</span>`;
      $("op-open-orders").innerHTML = (op.open_orders || []).map((o) => `<span class="pos-chip">${esc(o.tag)} ${o.side} ${o.qty} ${esc(o.symbol)}<button data-cancel="${esc(o.symbol)}|${o.order_id}">×</button></span>`).join("");
      $("op-open-orders").querySelectorAll("button[data-cancel]").forEach((btn) => btn.addEventListener("click", () => { const [sym, id] = btn.dataset.cancel.split("|"); reqJson(`/api/operator/cancel/${sym}/${id}`); }));
      $("op-trades-list").innerHTML = (op.trades || []).map((tr) => `<div class="tr-row"><span class="muted">t${tr.tick}</span><b>${esc(tr.symbol)}</b><span class="${tr.action.includes("BUY") || tr.action === "COVER" ? "pos" : "neg"}">${esc(tr.action)} ${tr.qty}</span><span style="text-align:right">${C.fmtPx(tr.price, tr.symbol)}</span></div>`).join("") || `<span class="muted tiny">No fills yet.</span>`;
    }

    // L2 Book
    const book = a.book;
    $("book-imb").textContent = `IMB ${book.imbalance >= 0 ? "+" : ""}${book.imbalance.toFixed(2)}`;
    if (depthMode) { $("depth-canvas").classList.remove("hidden"); $("ladder-wrap").classList.add("hidden"); C.drawDepth($("depth-canvas"), book, s.selected); }
    else {
      $("depth-canvas").classList.add("hidden"); $("ladder-wrap").classList.remove("hidden");
      const rawAsks = [...(book.asks || [])].slice(0, 8).reverse(), rawBids = [...(book.bids || [])].slice(0, 8);
      const maxQ = Math.max(1, ...rawAsks.map((l) => l.qty), ...rawBids.map((l) => l.qty));
      $("book-asks").innerHTML = rawAsks.map((l) => `<div class="book-row ask"><div class="bar" style="width:${(l.qty/maxQ)*100}%"></div><span class="px">${C.fmtPx(l.price, s.selected)}</span><span class="sz">${l.qty}</span><span class="ord">${l.orders}</span></div>`).join("");
      $("book-bids").innerHTML = rawBids.map((l) => `<div class="book-row bid"><div class="bar" style="width:${(l.qty/maxQ)*100}%"></div><span class="px">${C.fmtPx(l.price, s.selected)}</span><span class="sz">${l.qty}</span><span class="ord">${l.orders}</span></div>`).join("");
      $("book-mid-px").textContent = C.fmtPx(book.mid, s.selected);
      $("book-micro").textContent = `µ ${C.fmtPx(book.microprice, s.selected)}`;
    }
    $("tape-list").innerHTML = (s.tape || []).map((fl) => `<div class="tape-row ${fl.is_liquidation ? "liq" : ""}"><b>${esc(fl.symbol)}</b><span class="${fl.side === "BUY" ? "pos" : "neg"}">${C.fmtPx(fl.price, fl.symbol)}</span><span>${fl.qty}</span><span class="${fl.is_liquidation ? "neg" : "muted"}">${esc(fl.is_liquidation ? "LIQ" : fl.taker_species.split(" ")[0].slice(0,6).toUpperCase())}</span></div>`).join("");

    // Bottom tabs
    $("tbl-species").innerHTML = (s.leaderboard || []).map((r) => `<tr><td><b>${esc(r.species)}</b></td><td class="num muted">${r.count}</td><td class="num">${fmtPnl(r.equity).replace("+","")}</td><td class="num ${r.pnl>=0?"pos":"neg"}">${fmtPnl(r.pnl)}</td><td class="num ${r.pnl_pct>=0?"pos":"neg"}">${r.pnl_pct>=0?"+":""}${r.pnl_pct.toFixed(2)}%</td><td class="num muted">${r.volume.toLocaleString()}</td><td class="num ${r.liquidations>0?"neg":"muted"}">${r.liquidations}</td></tr>`).join("");
    $("tbl-options").innerHTML = (a.options || []).map((row) => `<tr>
      <td><button class="btn-mini pos" data-k="${row.strike}" data-kind="CALL" data-side="BUY">B</button></td>
      <td class="num pos">${C.fmtPx(row.call.price, s.selected)}</td><td class="num muted">${row.call.delta.toFixed(2)}</td>
      <td class="num strike-col">${C.fmtPx(row.strike, s.selected)}</td>
      <td class="num">${row.call.iv_pct.toFixed(0)}%</td><td class="num muted">${row.put.delta.toFixed(2)}</td>
      <td class="num neg">${C.fmtPx(row.put.price, s.selected)}</td>
      <td><button class="btn-mini neg" data-k="${row.strike}" data-kind="PUT" data-side="BUY">B</button></td>
    </tr>`).join("");
    $("tbl-options").querySelectorAll("button").forEach((btn) => btn.addEventListener("click", async () => {
      const res = await reqJson("/api/operator/option", { symbol: s.selected, strike: Number(btn.dataset.k), kind: btn.dataset.kind, side: btn.dataset.side, qty: 1, dte: s.selected_dte });
      $("opt-status").textContent = res.ok ? res.data.message : res.data.detail || "Rejected";
    }));
    const f = a.facts || {};
    $("facts-cards").innerHTML = [
      ["Excess Kurt", `${f.excess_kurtosis>=0?"+":""}${f.excess_kurtosis||0}`, f.fat_tails_pass?"pos":"neutral"],
      ["Vol ACF1", `${f.vol_clustering_acf1||0}`, f.vol_cluster_pass?"pos":"neutral"],
      ["Mid ACF1", `${f.mid_return_acf1??0}`, Math.abs(f.mid_return_acf1||0)<0.15?"pos":"neutral"],
      ["Trade ACF1", `${f.return_acf1||0}`, "neutral"],
      ["Roll Sprd", `${f.roll_spread_bps??0}bp`, "neutral"],
      ["Jarque-Bera", `${f.jarque_bera||0}`, f.fat_tails_pass?"pos":"neutral"],
    ].map(([l, v, c]) => `<div class="fact-card"><span>${l}</span><b class="${c}">${v}</b></div>`).join("");
    $("event-list").innerHTML = (s.events || []).map((e) => `<li class="event-item"><span class="muted">t${e.tick}</span><span class="ev-kind">${esc(e.symbol)}·${esc(e.kind)}</span><span class="${e.severity==="danger"?"neg":e.severity==="bull"?"pos":""}">${esc(e.message)}</span></li>`).join("");

    // Charts
    const res = C.drawCandles($("chart"), a, { ema: $("chk-ema").checked, fv: $("chk-fv").checked, vwap: $("chk-vwap").checked, collar: $("chk-collar").checked }, hoverIdx, hoverY, zoomCount);
    if (res.candle) {
      const c = res.candle;
      $("ohlc-cells").innerHTML = `<span>O <b>${C.fmtPx(c.o, s.selected)}</b></span><span>H <b>${C.fmtPx(c.h, s.selected)}</b></span><span>L <b>${C.fmtPx(c.l, s.selected)}</b></span><span>C <b class="${c.c>=c.o?"pos":"neg"}">${C.fmtPx(c.c, s.selected)}</b></span><span>V <b>${c.v}</b></span>`;
    }
    const mp = $("marker-pop");
    if (res.hoveredMarker) {
      mp.textContent = `[t${res.hoveredMarker.tick}] ${res.hoveredMarker.kind}: ${res.hoveredMarker.label}`;
      mp.style.left = `${Math.min(Math.max(8, res.hoveredMarker.x - 40), $("chart").clientWidth - 190)}px`;
      mp.style.top = `${Math.max(6, res.hoveredMarker.y - 34)}px`;
      mp.classList.remove("hidden");
    } else mp.classList.add("hidden");
    if (!$("tab-options").hidden) C.drawSmileGex($("smile-canvas"), a.gex_profile, s.selected);
    if (!$("tab-curves").hidden) C.drawEquityCurves($("equity-canvas"), s.equity_curves);
    if (!$("tab-analytics").hidden) { C.renderCorrTable($("corr-table"), s.correlation); C.drawHistogram($("hist-canvas"), a.histogram); }
  }

  function renderCompanies(s) {
    const list = s.economy?.companies || [];
    $("companies-grid").innerHTML = list.map((c) => {
      const badRating = ["BB", "B", "CCC", "D"].includes(c.credit_rating);
      return `<div class="card">
        <div class="card-head"><div><b style="font-size:13px">${esc(c.symbol)} · ${esc(c.name)}</b><div class="muted tiny">${esc(c.industry)} · ${c.employees.toLocaleString()} employees</div></div><span class="rating-badge ${badRating ? "bad" : ""}">${c.bankrupt ? "BANKRUPT" : c.credit_rating}</span></div>
        <div class="co-metrics">
          <div class="co-m"><span>Revenue/Q</span><b>${fmtUsdM(c.revenue_q_m)}</b></div>
          <div class="co-m"><span>Net Inc/Q</span><b class="${c.net_income_q_m>=0?"pos":"neg"}">${fmtUsdM(c.net_income_q_m)}</b></div>
          <div class="co-m"><span>Margin</span><b class="${c.margin_pct>=0?"pos":"neg"}">${c.margin_pct}%</b></div>
          <div class="co-m"><span>Cash</span><b class="${c.cash_m<0?"neg":""}">${fmtUsdM(c.cash_m)}</b></div>
          <div class="co-m"><span>Debt</span><b>${fmtUsdM(c.debt_m)}</b></div>
          <div class="co-m"><span>Interest/Q</span><b class="warn">${fmtUsdM(c.interest_exp_q_m)}</b></div>
          <div class="co-m"><span>EPS/Q</span><b>$${c.eps.toFixed(2)}</b></div>
          <div class="co-m"><span>P/E</span><b>${c.pe_ratio.toFixed(1)}×</b></div>
          <div class="co-m"><span>Div Yield</span><b>${c.dividend_yield_pct.toFixed(2)}%</b></div>
        </div>
        <div class="row-between mono tiny muted"><span>CEO Confidence</span><b>${c.ceo_confidence.toFixed(0)}/100</b></div>
        <div class="meter-bar"><div class="meter-fill ${c.ceo_confidence>65?"good":c.ceo_confidence>40?"warn":"bad"}" style="width:${c.ceo_confidence}%"></div></div>
        <div class="row-between mono tiny muted mt-8"><span>Rev (${(c.revenue_history||[]).length}Q) · ${esc(BANK_NAMES[c.lender_bank_id] || c.lender_bank_id || "First National")} · ${c.debt_coupon_pct.toFixed(2)}% cpn</span>${C.sparkSvg(c.revenue_history, (c.revenue_history||[]).slice(-1)[0] >= ((c.revenue_history||[])[0]||0))}</div>
      </div>`;
    }).join("");
  }

  function renderEconomy(s) {
    const ec = s.economy;
    if (!ec) return;
    $("gov-debt-lbl").textContent = `Debt/GDP ${ec.government.debt_gdp_pct.toFixed(1)}% · Deficit ${ec.government.deficit_gdp_pct >= 0 ? "+" : ""}${ec.government.deficit_gdp_pct.toFixed(1)}%`;
    $("cohorts-list").innerHTML = ec.cohorts.map((h) => `<div class="co-m">
      <div class="row-between mono tiny"><b>${esc(h.name)} (${h.share_pct}%)</b><span>Emp ${h.employment_pct.toFixed(1)}% · Conf ${h.confidence.toFixed(0)}</span></div>
      <div class="row-between mono tiny muted"><span>Inc $${h.avg_income_k}k</span><span>Sav $${h.savings_k.toFixed(1)}k</span><span>Debt $${h.debt_k}k</span><span>MPC ${(h.mpc*100).toFixed(0)}%</span></div>
      <div class="meter-bar"><div class="meter-fill ${h.confidence>60?"good":h.confidence>40?"warn":"bad"}" style="width:${h.confidence}%"></div></div>
    </div>`).join("");
    C.drawMacroChart && C.drawMacroChart($("macro-canvas-2"), ec.history);
    const acc = ec.accounting || {};
    if ($("sfc-meta")) $("sfc-meta").textContent = `${acc.balanced !== false ? "Balanced 0.0¢" : `ERR ${acc.global_sum_cents}¢`} · ${acc.total_entries || 0} journal entries`;
    C.drawSankey && C.drawSankey($("sankey-canvas"), acc.flows || []);
  }

  function renderBanks(s) {
    const ec = s.economy;
    if (!ec) return;
    $("banks-grid").innerHTML = ec.banks.map((b) => {
      const capTone = b.capital_ratio_pct > 9 ? "good" : b.capital_ratio_pct > 5 ? "warn" : "bad";
      return `<div class="card">
        <div class="card-head"><b>${esc(b.name)}</b><span class="rating-badge ${b.failed ? "bad" : ""}">${b.failed ? "FAILED" : "SOLVENT"}</span></div>
        <div class="co-metrics">
          <div class="co-m"><span>Deposits</span><b>$${(b.deposits_m/1000).toFixed(1)}B</b></div>
          <div class="co-m"><span>Loans</span><b>$${(b.loans_m/1000).toFixed(1)}B</b></div>
          <div class="co-m"><span>Reserves</span><b class="${b.reserves_m<0?"neg":""}">$${(b.reserves_m/1000).toFixed(1)}B</b></div>
          <div class="co-m"><span>Capital %</span><b class="${capTone==="bad"?"neg":capTone==="warn"?"warn":"pos"}">${b.capital_ratio_pct.toFixed(1)}%</b></div>
          <div class="co-m"><span>Defaults</span><b class="warn">${b.default_rate_pct.toFixed(2)}%</b></div>
          <div class="co-m"><span>Emergency</span><b>$${(b.emergency_borrowing_m/1000).toFixed(1)}B</b></div>
        </div>
        <div class="row-between mono tiny muted"><span>Depositor Confidence</span><b>${b.confidence.toFixed(0)}/100</b></div>
        <div class="meter-bar"><div class="meter-fill ${b.confidence>70?"good":b.confidence>45?"warn":"bad"}" style="width:${b.confidence}%"></div></div>
      </div>`;
    }).join("");
    $("cb-last-dec").textContent = ec.central_bank.last_decision;
    $("cb-regime").value = ec.central_bank.regime;
    if (document.activeElement !== $("cb-rate-in")) $("cb-rate-in").value = ec.central_bank.policy_rate_pct.toFixed(2);
    C.drawNetworkGraph && C.drawNetworkGraph($("network-canvas"), ec.banks, ec.companies, ec.cohorts, ec.network_edges);
  }

  function renderAgents(s) {
    $("strat-weights").innerHTML = Object.entries(s.strategy_weights || {}).map(([k, v]) => `<div class="ind-tile"><span>${esc(k)}</span><b class="${v>1.05?"pos":v<0.95?"warn":"neutral"}">${Number(v).toFixed(2)}×</b><small>Adaptive weight</small></div>`).join("");
    $("tbl-personas").innerHTML = (s.personas || []).map((r) => {
      const tl = r.tier === "frontier" ? "T3" : r.tier === "workhorse" ? "T2" : "T1";
      return `<tr class="persona-row" data-aid="${esc(r.agent_id)}"><td><span class="tier-badge tier-${esc(r.tier)}">${tl}</span></td><td><b>${esc(r.handle)}</b></td><td class="muted">${esc(r.role)}</td><td class="num ${r.pnl>=0?"pos":"neg"}">${fmtPnl(r.pnl)}</td><td class="num ${r.pnl_pct>=0?"pos":"neg"}">${r.pnl_pct>=0?"+":""}${r.pnl_pct.toFixed(1)}%</td><td class="num muted">${r.max_dd_pct.toFixed(1)}%</td><td class="num ${r.liquidations>0?"neg":"muted"}">${r.liquidations}</td></tr>`;
    }).join("");
    $("tbl-personas").querySelectorAll("tr[data-aid]").forEach((tr) => tr.addEventListener("click", async () => {
      const res = await reqJson(`/api/agent/${tr.dataset.aid}/inspect`, null, "GET");
      if (!res.ok) return;
      const d = res.data;
      $("insp-tier").textContent = `${d.tier.toUpperCase()} · Hit ${d.hit_rate}%`;
      const bars = Object.entries(d.traits || {}).map(([k, v]) => `<div class="trait-row"><span class="muted">${esc(k.replaceAll("_"," "))}</span><div class="meter-bar"><div class="meter-fill ${v>75?"warn":"good"}" style="width:${v}%"></div></div><b>${v}</b></div>`).join("");
      const pos = Object.entries(d.positions || {}).map(([k, v]) => `<span class="pos-chip">${esc(k)} ${v>0?"+":""}${v}</span>`).join("") || `<span class="muted tiny">Flat</span>`;
      const mems = (d.memories || []).map((m) => `<div class="causal-item">${esc(m)}</div>`).join("") || `<div class="muted tiny">No recorded decisions yet.</div>`;
      $("inspector-body").innerHTML = `<div class="stack-sm">
        <div><b style="font-size:13px">${esc(d.handle)}</b> <span class="muted">${esc(d.role)}</span><div class="mono tiny ${d.pnl>=0?"pos":"neg"}">PnL ${fmtPnl(d.pnl)} (${d.pnl_pct>=0?"+":""}${d.pnl_pct.toFixed(2)}%) · Eq $${(d.equity/1000).toFixed(1)}k</div></div>
        <div class="chip-row">${pos}</div>
        <div><div class="mini-label">Psychological Profile</div>${bars}</div>
        ${d.rivalry ? `<div class="mono tiny warn">Rivalry: ${esc(d.rivalry)}</div>` : ""}
        <div><div class="mini-label">Persistent Memory (SQLite)</div><div class="stack-xs">${mems}</div></div>
      </div>`;
    }));
  }

  function renderNewsroom(s) {
    $("outlets-grid").innerHTML = (s.economy?.outlets || []).map((o) => `<div class="outlet-card"><b>${esc(o.name)}</b><div class="mono tiny muted">${esc(o.handle)}</div><div class="mono tiny mt-8"><span class="${o.reliability>=0.85?"pos":o.reliability>=0.55?"warn":"neg"}">${Math.round(o.reliability*100)}% rel</span> · ${o.delay_ticks}t delay</div></div>`).join("");
    const q = wireQuery.toLowerCase();
    const posts = (s.forum || []).filter((p) => {
      if (wireFilter === "SYM" && p.symbol !== s.selected) return false;
      if (wireFilter === "LLM" && p.source !== "llm") return false;
      if ((wireFilter === "BULL" || wireFilter === "BEAR") && p.stance !== wireFilter) return false;
      if (wireFilter === "NEWS" && !["wire", "rumor", "user"].includes(p.source)) return false;
      if (q && !`${p.handle} ${p.author_name} ${p.text} ${p.symbol}`.toLowerCase().includes(q)) return false;
      return true;
    });
    const symBtn = document.querySelector('.wf[data-wf="SYM"]');
    if (symBtn) symBtn.textContent = `Sym · ${s.selected}`;
    $("forum-list").innerHTML = posts.length ? posts.map((p) => {
      const isHold = !p.action_summary || p.action_summary === "HOLD";
      const cls = p.source === "wire" ? "news" : p.source === "rumor" ? "rumor" : p.source === "user" ? "user" : (isHold ? "is-hold" : "");
      return `<article class="post ${cls}">
        <div class="post-head"><div><b>${esc(p.author_name)}</b> <span class="muted mono tiny">${esc(p.handle)}</span></div><div class="row gap-4">${p.source==="llm"?`<span class="tag tag-llm">LLM</span>`:""}<span class="tag tag-SYM">${esc(p.symbol)}</span><span class="tag tag-${esc(p.stance)}">${esc(p.stance)}</span></div></div>
        ${p.reply_to_handle ? `<div class="mono tiny" style="color:var(--accent)">↳ replying to ${esc(p.reply_to_handle)}</div>` : ""}
        <div class="post-text">${esc(p.text)}</div>
        <div class="post-foot mono tiny muted"><span>${esc(p.action_summary || p.role)}</span><span>♥ ${p.likes||0} · t${p.tick}</span></div>
      </article>`;
    }).join("") : `<div class="muted tiny" style="padding:18px;text-align:center">No posts match this filter yet.</div>`;
  }

  function renderTimelines(s) {
    const mv = s.multiverse || {};
    const cps = mv.checkpoints || [];
    $("cp-list").innerHTML = cps.map((c) => `<div class="row-between causal-item"><span><b>${esc(c.label)}</b> · t${c.tick} (seed ${c.seed})</span><button class="btn-mini" data-restore="${esc(c.id)}">Restore</button></div>`).join("") || `<div class="muted tiny">No checkpoints saved yet.</div>`;
    $("cp-list").querySelectorAll("button[data-restore]").forEach((b) => b.addEventListener("click", () => reqJson(`/api/multiverse/restore/${b.dataset.restore}`)));
    const curVal = $("tl-cp").value;
    $("tl-cp").innerHTML = `<option value="">Live state</option>` + cps.map((c) => `<option value="${esc(c.id)}">${esc(c.label)} (t${c.tick})</option>`).join("");
    $("tl-cp").value = curVal;

    const tl = mv.last_timelines;
    if (tl?.branches?.length) {
      $("tl-meta").textContent = `Base t${tl.base_tick} · ${tl.ticks} ticks · Seed ${tl.seed}`;
      $("tbl-timelines").innerHTML = tl.branches.map((b) => `<tr><td><b>${esc(b.label)}</b></td><td class="num ${b.spy_pct>=0?"pos":"neg"}">${b.spy_pct>=0?"+":""}${b.spy_pct.toFixed(2)}%</td><td class="num">${b.gdp_growth.toFixed(2)}%</td><td class="num">${b.unemployment.toFixed(2)}%</td><td class="num">${b.inflation.toFixed(2)}%</td><td class="num ${b.bank_failures>0?"neg":""}">${b.bank_failures}</td><td class="num">${b.debt_gdp.toFixed(1)}%</td><td class="num">${b.vix.toFixed(1)}</td><td class="num">${b.liquidations}</td><td class="muted">${esc(b.tape_hash)}</td></tr>`).join("");
      C.drawTimelines && C.drawTimelines($("timelines-canvas"), tl);
    }
    const bf = mv.last_butterfly;
    if (bf?.curve?.length) {
      $("bf-meta").textContent = `${bf.description} · Diverged at: ${bf.diverged_at_tick ? `t+${bf.diverged_at_tick}` : "none"} · NVDA Δ ${bf.final_nvda_diff_bps} bps · hashA ${bf.hash_a} vs hashB ${bf.hash_b}`;
      C.drawButterfly && C.drawButterfly($("butterfly-canvas"), bf);
    }
  }

  function renderCausality(s) {
    const list = s.economy?.causal_recent || [];
    $("causal-list").innerHTML = list.map((n) => `<div class="causal-item" data-nid="${n.node_id}"><div class="row-between"><b class="${n.severity==="danger"?"neg":n.severity==="warn"?"warn":"pos"}">${esc(n.kind)} · ${esc(n.symbol)}</b><span class="muted">t${n.tick} · #${n.node_id}</span></div><div class="muted">${esc(n.summary)}</div></div>`).join("") || `<div class="muted tiny">No causal events recorded yet. Trigger a shock, rate move, or bank run.</div>`;
    $("causal-list").querySelectorAll(".causal-item").forEach((el) => el.addEventListener("click", async () => {
      selectedCausalId = Number(el.dataset.nid);
      $("btn-ablate").disabled = false;
      $("ablate-box").classList.add("hidden");
      const res = await reqJson(`/api/causal/trace/${selectedCausalId}`, null, "GET");
      if (!res.ok) return;
      const chain = res.data.chain || [];
      $("causal-meta").textContent = `${chain.length} node(s) traced (#${selectedCausalId})`;
      $("causal-chain").innerHTML = chain.map((c, i) => `${i>0?`<div class="chain-arrow">↓</div>`:""}<div class="chain-node ${esc(c.severity)}"><div class="row-between mono tiny"><b>#${c.node_id} ${esc(c.kind)} (${esc(c.symbol)})</b><span class="muted">t${c.tick}</span></div><div>${esc(c.summary)}</div></div>`).join("");
    }));
  }

  function renderLab(s) {
    if (!presetsRendered && s.presets?.length) {
      presetsRendered = true;
      $("shock-grid").innerHTML = s.presets.map((p) => {
        const cls = p.code === "earnings_beat_weak_guide" ? "trap" : p.fv_shock_pct > 0 ? "bull" : p.fv_shock_pct < 0 ? "bear" : "warn";
        const tag = p.default_target === "ALL" ? "ALL" : `${p.fv_shock_pct > 0 ? "+" : ""}${p.fv_shock_pct}%`;
        return `<button class="shock-btn ${cls}" data-code="${esc(p.code)}" title="${esc(p.headline)}"><span>${esc(p.title)}</span><span class="mono tiny">${esc(tag)}</span></button>`;
      }).join("");
      $("shock-grid").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => reqJson(`/api/shock/${b.dataset.code}?target=${encodeURIComponent(state?.selected||"NVDA")}`)));
    }
    if (!scensRendered && s.scenarios?.length) {
      scensRendered = true;
      $("scen-grid").innerHTML = s.scenarios.map((sc) => `<div class="scen-card"><div><b>${esc(sc.title)}</b><p>${esc(sc.subtitle)} (${sc.beats} beats)</p></div><button class="btn-top btn-accent" data-sc="${esc(sc.id)}">Launch</button></div>`).join("");
      $("scen-grid").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { reqJson(`/api/scenario/${b.dataset.sc}`); switchView("overview"); }));
    }
    $("chk-pure").checked = Boolean(s.params?.llm_only_discovery);
    const hs = $("hist-status");
    if (s.historical) {
      hs.classList.remove("hidden");
      hs.textContent = `${s.historical.active ? "REPLAYING" : "DONE"} ${s.historical.symbol}: bar ${s.historical.cursor}/${s.historical.total} · Real $${s.historical.real_close} · Corr ${s.historical.corr} · RMSE ${s.historical.rmse_pct}%`;
    }
  }

  // Navigation & Topbar Events
  document.querySelectorAll(".nav-btn").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
  document.addEventListener("click", (e) => { if (e.target.dataset?.jump) switchView(e.target.dataset.jump); });
  $("btn-nav-toggle").addEventListener("click", () => $("sidenav").classList.toggle("open"));
  $("btn-toggle").addEventListener("click", () => reqJson("/api/control/toggle"));
  $("btn-step").addEventListener("click", () => reqJson("/api/control/step"));
  $("btn-cb").addEventListener("click", () => { const on = document.body.classList.toggle("colorblind"); C.setColorblind(on); state && renderActiveView(state); });
  $("btn-fullscreen").addEventListener("click", () => { document.querySelector(".markets-grid").classList.toggle("chart-full"); state && renderMarkets(state); });
  $("btn-depth-mode").addEventListener("click", () => { depthMode = !depthMode; $("btn-depth-mode").textContent = depthMode ? "Ladder" : "Chart"; state && renderMarkets(state); });
  $("sel-speed").addEventListener("change", (e) => reqJson("/api/params", { speed: Number(e.target.value) }));
  $("chk-cb").addEventListener("change", (e) => reqJson("/api/params", { circuit_breaker: e.target.checked }));
  $("chk-cal").addEventListener("change", (e) => reqJson("/api/params", { auto_calendar: e.target.checked }));
  $("chk-pure").addEventListener("change", (e) => reqJson("/api/params", { llm_only_discovery: e.target.checked }));
  ["chk-ema", "chk-fv", "chk-vwap", "chk-collar"].forEach((id) => $(id).addEventListener("change", () => state && renderMarkets(state)));

  // NL Command Bar + Preview
  $("btn-nl-preview").addEventListener("click", async () => {
    const text = $("nl-input").value.trim(); if (!text) return;
    const body = { headline: text, target: $("nl-target").value, mode: $("nl-mode").value };
    const res = await reqJson("/api/disrupt/preview", body);
    if (!res.ok) return;
    pendingPreview = body;
    const d = res.data;
    $("prev-title").textContent = `${d.title} (${d.category})`;
    $("prev-meta").textContent = `Target: ${d.primary_symbol} · Credibility: ${Math.round(d.credibility*100)}%`;
    $("prev-impacts").textContent = Object.entries(d.impacts || {}).map(([k, v]) => `${k} ${v>=0?"+":""}${v}%`).join(" · ");
    $("nl-preview-bar").classList.remove("hidden");
  });
  $("btn-prev-cancel").addEventListener("click", () => { pendingPreview = null; $("nl-preview-bar").classList.add("hidden"); });
  $("btn-prev-confirm").addEventListener("click", async () => {
    if (!pendingPreview) return;
    await reqJson("/api/disrupt", pendingPreview);
    pendingPreview = null; $("nl-input").value = ""; $("nl-preview-bar").classList.add("hidden");
  });
  $("nl-bar").addEventListener("submit", async (e) => {
    e.preventDefault(); const text = $("nl-input").value.trim(); if (!text) return;
    await reqJson("/api/disrupt", { headline: text, target: $("nl-target").value, mode: $("nl-mode").value });
    $("nl-input").value = ""; $("nl-preview-bar").classList.add("hidden");
  });

  // Policy & CB desk
  for (const [id, lbl, key, sfx] of [["pol-ctax","v-ctax","corp_tax_pct","%"],["pol-itax","v-itax","income_tax_pct","%"],["pol-spend","v-spend","spending_idx",""],["pol-reg","v-reg","regulation_idx",""],["pol-ext","v-ext","external_demand_idx",""]]) {
    $(id).addEventListener("input", (e) => { const v = Number(e.target.value); $(lbl).textContent = `${sfx ? v.toFixed(1) : v}${sfx}`; reqJson("/api/economy/policy", { [key]: v }); });
  }
  $("cb-regime").addEventListener("change", (e) => reqJson("/api/economy/policy", { cb_regime: e.target.value }));
  $("btn-cb-set").addEventListener("click", () => reqJson("/api/economy/policy", { policy_rate_pct: Number($("cb-rate-in").value) }));
  $("btn-bank-shock").addEventListener("click", () => reqJson("/api/economy/bank_shock?severity=0.45"));
  $("btn-bailout").addEventListener("click", () => reqJson("/api/economy/bailout?amount_m=55000"));

  // Multiverse
  $("btn-cp-save").addEventListener("click", () => reqJson("/api/multiverse/checkpoint", { label: $("cp-label").value.trim() }));
  $("btn-run-timelines").addEventListener("click", async () => {
    $("tl-meta").textContent = "Running 4 parallel timelines...";
    await reqJson("/api/multiverse/timelines", { ticks: Number($("tl-ticks").value || 60), checkpoint_id: $("tl-cp").value || null });
  });
  $("btn-run-butterfly").addEventListener("click", async () => {
    $("bf-meta").textContent = "Running controlled-RNG twin universes...";
    await reqJson("/api/multiverse/butterfly", { ticks: 60, perturbation: $("bf-pert").value });
  });
  $("btn-run-mc").addEventListener("click", async () => {
    $("mc-meta").textContent = "Running Monte Carlo fan...";
    const res = await reqJson("/api/multiverse/montecarlo", {
      n_runs: Number($("mc-runs").value || 12),
      ticks: Number($("mc-ticks").value || 40),
      shock: $("mc-shock").value,
    });
    if (!res.ok) { $("mc-meta").textContent = `Error: ${res.data?.detail || "failed"}`; return; }
    const d = res.data;
    $("mc-meta").textContent = `${d.n_runs} runs · ${d.ticks}t · shock ${d.shock} · Recession share ${d.recession_share_pct}%`;
    const rows = [["SPY %", d.spy_pct], ["GDP Growth %", d.gdp_growth], ["Unemployment %", d.unemployment], ["VIX", d.vix]];
    $("tbl-mc").innerHTML = rows.map(([lbl, m]) => `<tr><td><b>${lbl}</b></td><td class="num">${m.p10}</td><td class="num"><b>${m.p50}</b></td><td class="num">${m.p90}</td><td class="num muted">${m.mean}</td></tr>`).join("");
  });
  $("btn-ablate").addEventListener("click", async () => {
    if (!selectedCausalId) return;
    const box = $("ablate-box"); box.classList.remove("hidden"); box.textContent = `Running counterfactual ablation on #${selectedCausalId}...`;
    const res = await reqJson(`/api/causal/ablate/${selectedCausalId}`, { ticks: 40 });
    if (!res.ok) { box.textContent = `Error: ${res.data?.detail || "failed"}`; return; }
    const d = res.data;
    box.textContent = `COUNTERFACTUAL #${d.node_id} (${d.kind} ${d.symbol}, ${d.ticks}t)\nWITH event:    SPY ${d.with_event.spy_pct}% | GDP ${d.with_event.gdp}% | Unemp ${d.with_event.unemp}% | VIX ${d.with_event.vix} | Fails ${d.with_event.bank_fails}\nWITHOUT event: SPY ${d.without_event.spy_pct}% | GDP ${d.without_event.gdp}% | Unemp ${d.without_event.unemp}% | VIX ${d.without_event.vix} | Fails ${d.without_event.bank_fails}\nDELTA:         SPY ${d.delta.spy_pp >= 0 ? "+" : ""}${d.delta.spy_pp}pp | GDP ${d.delta.gdp_pp >= 0 ? "+" : ""}${d.delta.gdp_pp}pp | Unemp ${d.delta.unemp_pp >= 0 ? "+" : ""}${d.delta.unemp_pp}pp | VIX ${d.delta.vix_diff >= 0 ? "+" : ""}${d.delta.vix_diff}`;
  });

  // Lab & Replay
  for (const [id, lbl, key] of [["sl-panic","val-panic","retail_panic"],["sl-short","val-short","short_leverage"],["sl-mm","val-mm","mm_fear"]]) {
    $(id).addEventListener("input", (e) => { const v = Number(e.target.value); $(lbl).textContent = `${v.toFixed(1)}×`; reqJson("/api/params", { [key]: v }); });
  }
  $("btn-reset-custom").addEventListener("click", () => {
    const seed = Number($("reset-seed").value || 42);
    if (!confirm(`Reset simulation to seed ${seed}? Current session history will be cleared.`)) return;
    selectedCausalId = null; $("ablate-box").classList.add("hidden"); $("btn-ablate").disabled = true;
    reqJson("/api/control/reset", { seed });
  });
  $("btn-reset-rand").addEventListener("click", () => {
    const seed = Math.floor(Math.random() * 99999);
    if (!confirm(`Reset simulation to random seed ${seed}?`)) return;
    selectedCausalId = null; $("ablate-box").classList.add("hidden"); $("btn-ablate").disabled = true;
    reqJson("/api/control/reset", { seed });
  });
  $("btn-run-ab").addEventListener("click", async () => {
    const out = $("ab-result"); out.classList.remove("hidden"); out.textContent = "Running identical seed (LULD ON vs OFF)...";
    const res = await reqJson("/api/ab_compare", { seed: Number($("reset-seed").value || 42), ticks: 120, shock: "war_hormuz" });
    if (!res.ok) { out.textContent = "Error running A/B test"; return; }
    const d = res.data, on = d.cb_on, off = d.cb_off;
    out.textContent = `A/B TEST (seed ${d.seed}, ${d.ticks}t, ${d.shock})\nLULD ON:  SPY ${on.spy_chg_pct}% | NVDA ${on.nvda_chg_pct}% | Peak VIX ${on.max_vix} | Halts ${on.halts} | Liqs ${on.liquidations}\nLULD OFF: SPY ${off.spy_chg_pct}% | NVDA ${off.nvda_chg_pct}% | Peak VIX ${off.max_vix} | Halts ${off.halts} | Liqs ${off.liquidations}`;
  });
  $("btn-hist-load").addEventListener("click", async () => {
    const hs = $("hist-status"); hs.classList.remove("hidden");
    const files = Array.from($("hist-file").files || []); if (!files.length) { hs.textContent = "Pick CSV file(s) first."; return; }
    const tpb = Number($("hist-tpb").value || 3);
    if (files.length === 1) {
      const res = await reqJson("/api/replay/load_csv", { symbol: $("hist-sym-sel").value, csv: await files[0].text(), ticks_per_bar: tpb, name: files[0].name });
      hs.textContent = res.ok ? `Loaded ${res.data.total} bars on ${res.data.symbol}.` : `Error: ${res.data?.detail || "invalid"}`;
    } else {
      const csv_map = {}, names = {};
      for (const f of files) {
        const up = f.name.toUpperCase();
        const sym = SYMS.find((x) => up.includes(x)) || $("hist-sym-sel").value;
        csv_map[sym] = await f.text(); names[sym] = f.name;
      }
      const res = await reqJson("/api/replay/load_multi_csv", { csv_map, ticks_per_bar: tpb, names });
      hs.textContent = res.ok ? `Loaded multi-symbol replay: ${Object.keys(csv_map).join(", ")}.` : `Error: ${res.data?.detail || "invalid"}`;
    }
  });
  $("btn-hist-stop").addEventListener("click", async () => { await reqJson("/api/replay/stop_csv"); $("hist-status").classList.add("hidden"); });

  // Markets controls & Accessible Tabs
  $("op-type").addEventListener("change", () => $("op-lmt").classList.toggle("hidden", ["MARKET","IOC","FOK"].includes($("op-type").value)));
  document.querySelectorAll(".order-row button").forEach((b) => b.addEventListener("click", async () => {
    const ot = $("op-type").value, val = Number($("op-lmt").value || 0);
    const rawQty = Number($("op-qty").value || 0);
    if (!Number.isFinite(rawQty) || rawQty < 1 || rawQty > 5000) {
      $("op-msg").textContent = "Quantity must be between 1 and 5,000.";
      return;
    }
    const body = { symbol: state?.selected || "NVDA", action: b.dataset.act, qty: Math.floor(rawQty), order_type: ot };
    if (["LIMIT","IOC","FOK"].includes(ot) && val > 0) body.limit_price = val;
    if (ot === "STOP" && val > 0) body.stop_price = val;
    if (ot === "TRAILING_STOP") body.trail_pct = val > 0 ? val : 2.0;
    const res = await reqJson("/api/operator/order", body);
    $("op-msg").textContent = res.ok ? res.data.message : res.data.detail || "Rejected";
  }));
  document.querySelectorAll(".sz-btn").forEach((b) => b.addEventListener("click", () => {
    if (!state) return;
    $("op-qty").value = Math.max(1, Math.floor(((state.operator?.cash || 100000) * Number(b.dataset.frac)) / Math.max(0.01, state.active?.price || 100)));
  }));
  $("btn-flatten").addEventListener("click", async () => { const res = await reqJson("/api/operator/flatten"); $("op-msg").textContent = res.ok ? res.data.message : "Failed"; });
  document.querySelectorAll(".dt-btn").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".dt-btn").forEach((x) => x.classList.remove("active")); b.classList.add("active");
    $("desk-ticket").classList.toggle("hidden", b.dataset.dt !== "ticket");
    $("desk-trades").classList.toggle("hidden", b.dataset.dt !== "trades");
  }));
  document.querySelectorAll(".dte-btn").forEach((b) => b.addEventListener("click", () => selectAsset(state?.selected || "NVDA", Number(b.dataset.dte), undefined)));
  document.querySelectorAll(".tf-btn").forEach((b) => b.addEventListener("click", () => selectAsset(state?.selected || "NVDA", undefined, Number(b.dataset.tf))));
  document.querySelectorAll(".wf").forEach((b) => b.addEventListener("click", () => { wireFilter = b.dataset.wf; document.querySelectorAll(".wf").forEach((x) => x.classList.remove("active")); b.classList.add("active"); state && renderNewsroom(state); }));
  $("wire-search").addEventListener("input", (e) => { wireQuery = e.target.value; state && renderNewsroom(state); });
  document.querySelectorAll('.tab-btn[role="tab"]').forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll('.tab-btn[role="tab"]').forEach((x) => { x.classList.remove("active"); x.setAttribute("aria-selected", "false"); });
    document.querySelectorAll('.tab-pane[role="tabpanel"]').forEach((p) => { p.hidden = true; });
    t.classList.add("active"); t.setAttribute("aria-selected", "true");
    $(`tab-${t.dataset.tab}`).hidden = false;
    state && renderMarkets(state);
  }));

  // Chart hover & zoom
  $("chart").addEventListener("mousemove", (e) => {
    if (!state?.active?.candles?.length) return;
    const r = $("chart").getBoundingClientRect();
    const len = zoomCount > 0 ? Math.min(state.active.candles.length, zoomCount) : state.active.candles.length;
    const count = Math.max(len, 24);
    const idx = Math.floor(((e.clientX - r.left - 8) / (r.width - 76)) * count);
    hoverIdx = idx >= 0 && idx < len ? idx : null; hoverY = e.clientY - r.top;
    renderMarkets(state);
  });
  $("chart").addEventListener("wheel", (e) => {
    if (!state?.active?.candles?.length) return;
    e.preventDefault();
    const maxLen = state.active.candles.length;
    if (zoomCount === 0) zoomCount = maxLen;
    zoomCount = Math.max(12, Math.min(maxLen, zoomCount + (e.deltaY > 0 ? 8 : -8)));
    if (zoomCount >= maxLen) zoomCount = 0;
    renderMarkets(state);
  }, { passive: false });
  $("chart").addEventListener("mouseleave", () => { hoverIdx = null; hoverY = null; $("marker-pop").classList.add("hidden"); state && renderMarkets(state); });
  window.addEventListener("resize", () => state && renderActiveView(state));

  // Modals & LLM Config
  document.querySelectorAll(".modal-x").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
  $("btn-api").addEventListener("click", () => $("api-dialog").showModal());
  const openCmd = () => {
    const views = ["overview","markets","companies","economy","banks","agents","newsroom","timelines","causality","lab"];
    const renderCmd = (q = "") => {
      const items = [
        ...views.map((v) => ({ lbl: `View: ${VIEW_LABELS[v] || v}`, tag: "NAV", fn: () => switchView(v) })),
        ...SYMS.map((s) => ({ lbl: `Asset: ${s}`, tag: "SYM", fn: () => { selectAsset(s); switchView("markets"); } })),
        ...(state?.scenarios || []).map((sc) => ({ lbl: `Scenario: ${sc.title}`, tag: "SCEN", fn: () => { reqJson(`/api/scenario/${sc.id}`); switchView("overview"); } })),
        { lbl: "LLM Router & Credit Caps", tag: "MODAL", fn: () => $("btn-llm").click() },
      ].filter((it) => it.lbl.toLowerCase().includes(q.toLowerCase()));
      $("cmd-list").innerHTML = items.map((it, i) => `<button class="cmd-item" data-ci="${i}"><span>${esc(it.lbl)}</span><span class="muted">${it.tag}</span></button>`).join("");
      $("cmd-list").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { items[Number(b.dataset.ci)].fn(); $("cmd-dialog").close(); }));
    };
    $("cmd-input").value = ""; renderCmd(); $("cmd-input").oninput = (e) => renderCmd(e.target.value);
    $("cmd-dialog").showModal(); $("cmd-input").focus();
  };
  $("btn-cmd").addEventListener("click", openCmd);

  const dlg = $("llm-dialog");
  $("btn-llm").addEventListener("click", () => {
    const l = state?.llm || {};
    $("llm-url").value = l.base_url || "http://localhost:11434/v1";
    $("llm-fast").value = l.model_fast || "";
    $("llm-work").value = l.model_workhorse || "";
    $("llm-front").value = l.model_frontier || "";
    $("llm-interval").value = l.min_interval_sec || 8.0;
    $("llm-conc").value = l.max_concurrency || 1;
    $("llm-max-calls").value = l.max_calls_session ?? 80;
    $("llm-max-tokens").value = l.max_tokens_session ?? 80000;
    $("llm-event-only").checked = l.event_only !== false;
    $("llm-enabled").checked = l.configured ? Boolean(l.enabled) : true;
    $("llm-save-env").checked = !l.configured;
    $("llm-key").value = "";
    $("model-list").innerHTML = (l.discovered_models || []).map((m) => `<option value="${esc(m)}"></option>`).join("");
    $("llm-stats").textContent = `Configured: ${l.configured ? "YES" : "NO"} | Eco: ${l.event_only !== false ? "ON" : "OFF"}\nBudget: ${l.budget_calls_used||0}/${l.max_calls_session??80} calls · ${(l.budget_tokens_used||0).toLocaleString()}/${(l.max_tokens_session??80000).toLocaleString()} tok\nOK: ${l.calls_ok||0} | Err: ${l.calls_err||0}${l.last_error ? ` | Last: ${l.last_error}` : ""}${l.last_raw_preview ? `\nPreview: ${l.last_raw_preview}` : ""}`;
    dlg.showModal();
  });
  $("btn-reset-budget").addEventListener("click", async () => {
    const res = await reqJson("/api/llm/reset_budget");
    if (res.ok && state) { state.llm = res.data; renderShell(state); $("llm-stats").textContent = "Budget reset to 0."; }
  });
  $("btn-probe").addEventListener("click", async () => {
    const cfg = { base_url: $("llm-url").value.trim() }; const k = $("llm-key").value.trim(); if (k) cfg.api_key = k;
    await reqJson("/api/llm/config", cfg);
    const res = await reqJson("/api/llm/probe"); const ms = res.data?.models || [];
    $("model-list").innerHTML = ms.map((m) => `<option value="${esc(m)}"></option>`).join("");
    $("llm-stats").textContent = ms.length ? `Discovered ${ms.length} models: ${ms.slice(0,12).join(", ")}` : `0 models (${res.data?.last_error || "check URL/key"})`;
  });
  $("llm-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const b = {
      base_url: $("llm-url").value.trim(), model_fast: $("llm-fast").value.trim(),
      model_workhorse: $("llm-work").value.trim(), model_frontier: $("llm-front").value.trim(),
      min_interval_sec: Number($("llm-interval").value) || 8.0, max_concurrency: Number($("llm-conc").value) || 1,
      event_only: $("llm-event-only").checked,
      max_calls_session: Math.max(0, Number($("llm-max-calls").value || 0)),
      max_tokens_session: Math.max(0, Number($("llm-max-tokens").value || 0)),
      enabled: $("llm-enabled").checked, save_env: $("llm-save-env").checked,
    };
    const k = $("llm-key").value.trim(); if (k) b.api_key = k;
    const res = await reqJson("/api/llm/config", b);
    if (!res.ok) { $("llm-stats").textContent = `Save failed: ${res.data?.detail || "check fields"}`; return; }
    if (state) { state.llm = res.data; renderShell(state); }
    dlg.close();
  });

  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openCmd(); return; }
    if (["INPUT","TEXTAREA","SELECT"].includes(e.target.tagName)) return;
    if (e.code === "Space") { e.preventDefault(); reqJson("/api/control/toggle"); }
    else if (e.key === "/") { e.preventDefault(); $("nl-input").focus(); }
    else if (e.key.toLowerCase() === "f" && currentView === "markets") $("btn-fullscreen").click();
    else if (e.key >= "1" && e.key <= "9") selectAsset(SYMS[Number(e.key) - 1]);
    else if (e.key === "0") selectAsset(SYMS[9]);
  });

  connectWS();
})();
