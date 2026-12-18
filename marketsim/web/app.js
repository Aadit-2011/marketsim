(() => {
  const $ = (id) => document.getElementById(id);
  const C = window.MSCharts;
  const SYMS = ["SPY", "NVDA", "AAPL", "TSLA", "JPM", "LMT", "GOLD", "OIL", "TLT", "BTC"];
  let state = null, ws = null, presetsRendered = false, depthMode = false, sfxOn = false;
  let hoverIdx = null, hoverY = null, zoomCount = 0, wireFilter = "ALL", wireQuery = "";
  let prevPrices = {}, unreadEvents = 0, unreadPersonas = 0, lastEventId = 0, lastLlmCalls = 0, lastLiqs = 0;

  const esc = (s) => String(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const fmtPnl = (n) => `${n > 0 ? "+" : n < 0 ? "-" : ""}$${Math.abs(n || 0).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;

  function beep(freq = 420, dur = 0.08) {
    if (!sfxOn) return;
    try {
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      const o = ac.createOscillator(), g = ac.createGain();
      o.frequency.value = freq; g.gain.value = 0.04; o.connect(g).connect(ac.destination); o.start(); o.stop(ac.currentTime + dur);
    } catch {}
  }

  async function reqJson(url, body = {}) {
    try {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      return { ok: res.ok, data: await res.json().catch(() => ({})) };
    } catch { return { ok: false, data: { detail: "Network error" } }; }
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
    // Preserve cached sparklines on tickers and append latest tick price.
    const prevSparks = Object.fromEntries((state.tickers || []).map((t) => [t.symbol, t.spark || []]));
    if (msg.tickers) {
      next.tickers = msg.tickers.map((t) => {
        const sp = t.spark || [...(prevSparks[t.symbol] || []).slice(-17), t.price];
        return { ...t, spark: sp };
      });
    }
    // Patch candles cleanly inside existing snapshot while preserving options/gex/hist/facts.
    const prevCandles = [...(state.active?.candles || [])];
    const patch = msg.active_patch || {};
    for (const nc of patch.last_candles || []) {
      const idx = prevCandles.findIndex((c) => c.i === nc.i);
      if (idx >= 0) prevCandles[idx] = nc; else prevCandles.push(nc);
    }
    next.active = { ...state.active, ...patch, candles: prevCandles.slice(-150) };
    // Preserve longer tape/leaderboard/trades history across compact delta ticks.
    if (msg.tape) {
      const seenT = new Set(msg.tape.map((x) => `${x.tick}-${x.symbol}-${x.price}-${x.qty}-${x.side}`));
      next.tape = [...msg.tape, ...(state.tape || []).filter((x) => !seenT.has(`${x.tick}-${x.symbol}-${x.price}-${x.qty}-${x.side}`))].slice(0, 34);
    }
    if (msg.operator && state.operator?.trades?.length && (msg.operator.trades?.length || 0) <= 5) {
      const seenTr = new Set((msg.operator.trades || []).map((x) => `${x.tick}-${x.symbol}-${x.action}-${x.qty}-${x.price}`));
      next.operator = { ...msg.operator, trades: [...(msg.operator.trades || []), ...(state.operator.trades || []).filter((x) => !seenTr.has(`${x.tick}-${x.symbol}-${x.action}-${x.qty}-${x.price}`))].slice(0, 25) };
    }
    // Merge forum & events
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
      const msg = JSON.parse(ev.data);
      state = mergeFrame(msg);
      if (state.total_liquidations > lastLiqs) beep(220, 0.14);
      lastLiqs = state.total_liquidations;
      const topEv = state.events?.[0]?.event_id || 0;
      if (topEv > lastEventId && lastEventId > 0 && !$("tab-events").classList.contains("active")) unreadEvents++;
      lastEventId = Math.max(lastEventId, topEv);
      const calls = state.llm?.calls_ok || 0;
      if (calls > lastLlmCalls && !$("tab-personas").classList.contains("active")) unreadPersonas++;
      lastLlmCalls = calls;
      render(state);
    };
  }

  function renderStrip(tickers, sel) {
    $("ticker-strip").innerHTML = (tickers || []).map((t) => {
      const prev = prevPrices[t.symbol];
      const flash = prev !== undefined && t.price !== prev ? (t.price > prev ? "flash-up" : "flash-dn") : "";
      prevPrices[t.symbol] = t.price;
      const cls = t.change_pct > 0 ? "pos" : t.change_pct < 0 ? "neg" : "neutral";
      return `<div class="t-chip ${t.symbol === sel ? "selected" : ""} ${t.halted ? "halted" : ""} ${flash}" data-sym="${esc(t.symbol)}">
        <div class="t-top"><span class="t-sym">${esc(t.symbol)}</span>${C.sparkSvg(t.spark, t.change_pct >= 0)}</div>
        <div class="t-bot"><span>${C.fmtPx(t.price, t.symbol)}</span><span class="${cls}">${t.change_pct >= 0 ? "+" : ""}${t.change_pct.toFixed(1)}%</span></div>
      </div>`;
    }).join("");
    $("ticker-strip").querySelectorAll(".t-chip").forEach((el) => el.addEventListener("click", () => selectAsset(el.dataset.sym)));
  }

  function renderPresets(presets) {
    if (presetsRendered || !presets?.length) return;
    presetsRendered = true;
    $("shock-grid").innerHTML = presets.map((p) => {
      const cls = p.code === "earnings_beat_weak_guide" ? "trap" : p.fv_shock_pct > 0 ? "bull" : p.fv_shock_pct < 0 ? "bear" : "warn";
      const tag = p.default_target === "ALL" ? "ALL" : `${p.fv_shock_pct > 0 ? "+" : ""}${p.fv_shock_pct}%`;
      return `<button class="shock-btn ${cls}" data-code="${esc(p.code)}" title="${esc(p.headline)}"><span>${esc(p.title)}</span><span class="pct">${esc(tag)}</span></button>`;
    }).join("");
    $("shock-grid").querySelectorAll("button").forEach((b) =>
      b.addEventListener("click", () => { beep(520, 0.06); reqJson(`/api/shock/${b.dataset.code}?target=${encodeURIComponent(state?.selected || "NVDA")}`); })
    );
  }

  function regimeClass(r) {
    return r === "FLASH CRASH" ? "regime-crash" : r === "HALTED" ? "regime-halted" : r === "SHORT SQUEEZE" ? "regime-squeeze" : r === "VOLATILE" ? "regime-volatile" : r === "TRENDING" ? "regime-trending" : "regime-calm";
  }

  function renderHeader(s) {
    const a = s.active;
    $("clk-time").textContent = s.clock?.time_et || "09:30 ET";
    $("clk-phase").textContent = s.clock?.phase || "CONTINUOUS";
    $("m-vix").textContent = s.vix.toFixed(1);
    $("m-vix").className = s.vix >= 30 ? "neg" : s.vix >= 22 ? "neutral" : "pos";
    $("m-agents").textContent = s.total_agents;
    $("m-liqs").textContent = s.total_liquidations;
    const nxt = s.calendar?.[0];
    if (nxt) {
      const shortTitle = nxt.title.split(" ").slice(0, 2).join(" ");
      $("m-cal").textContent = `${shortTitle} (${nxt.in_ticks}t)`;
      $("cal-chip").classList.toggle("urgent", nxt.in_ticks <= 10);
    }
    const sb = $("scen-badge");
    sb.textContent = s.active_scenario || "";
    sb.classList.toggle("hidden", !s.active_scenario);
    $("btn-toggle").textContent = s.running ? "Pause" : "Resume";
    $("sel-speed").value = String(s.speed);
    $("btn-csv").href = `/api/replay/csv/${a.symbol}`;
    $("chk-pure").checked = Boolean(s.params?.llm_only_discovery);

    const llm = s.llm || {};
    const live = llm.enabled && llm.configured;
    $("llm-dot").className = live ? (llm.budget_paused || (llm.calls_err > llm.calls_ok && llm.last_error) ? "llm-dot err" : "llm-dot active") : "llm-dot";
    $("llm-label").textContent = !live
      ? "RULES (24)"
      : llm.budget_paused
        ? `LLM · CAP`
        : llm.calls_err > 0 && llm.calls_ok === 0
          ? `LLM · ERR ${llm.calls_err}`
          : `${llm.event_only ? "ECO" : "LLM"} · ${llm.calls_ok}${llm.in_flight ? " ⟳" : ""}`;
    $("llm-banner").classList.toggle("hidden", live);

    $("active-sym").textContent = a.symbol;
    $("active-name").textContent = a.name;
    $("active-px").textContent = C.fmtPx(a.price, a.symbol);
    const ch = $("active-chg"); ch.textContent = `${a.change_pct >= 0 ? "+" : ""}${a.change_pct.toFixed(2)}%`;
    ch.className = `delta ${a.change_pct > 0 ? "pos" : a.change_pct < 0 ? "neg" : "neutral"}`;
    const rg = $("active-regime"); rg.textContent = a.regime; rg.className = `pill ${regimeClass(a.regime)}`;
    $("a-iv").textContent = `${a.iv_pct.toFixed(0)}%`;
    $("a-gex").textContent = `${a.net_dealer_gamma >= 0 ? "+" : ""}${a.net_dealer_gamma.toFixed(1)}M`;
    $("a-vpin").textContent = (a.vpin || 0).toFixed(2);
    $("a-brw").textContent = `${(a.borrow_bps || 0).toFixed(0)}bp`;
    $("a-sprd").textContent = `${a.spread_bps.toFixed(0)}bp`;
    $("a-ofi").textContent = `${a.ofi >= 0 ? "+" : ""}${a.ofi.toFixed(2)}`;
    const rEl = $("a-rsi"); rEl.textContent = a.rsi.toFixed(0);
    rEl.className = a.rsi >= 70 ? "rsi-val rsi-hot" : a.rsi <= 30 ? "rsi-val rsi-cold" : "rsi-val";
    $("a-kurt").textContent = `${a.kurtosis >= 0 ? "+" : ""}${a.kurtosis.toFixed(1)}`;
    $("tape-hash").textContent = `#${s.tape_hash}`;
    $("book-sym").textContent = a.symbol; $("hist-sym").textContent = a.symbol;
    $("halt-banner").classList.toggle("hidden", !a.halted);
    $("cons-fill").style.width = `${s.bull_consensus_pct}%`;
    $("m-cons").textContent = `${s.bull_consensus_pct}% B`;
    document.querySelectorAll(".dte-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.dte) === s.selected_dte));
    document.querySelectorAll(".tf-btn").forEach((b) => b.classList.toggle("active", Number(b.dataset.tf) === s.selected_tf));

    const be = $("badge-events"); be.textContent = unreadEvents > 9 ? "9+" : unreadEvents; be.classList.toggle("hidden", unreadEvents === 0);
    const bp = $("badge-personas"); bp.textContent = unreadPersonas > 9 ? "9+" : unreadPersonas; bp.classList.toggle("hidden", unreadPersonas === 0);
  }

  function renderOperator(op) {
    if (!op) return;
    $("op-cash").textContent = `$${(op.cash / 1000).toFixed(1)}k`;
    $("op-eq").textContent = `$${(op.equity / 1000).toFixed(1)}k`;
    const pEl = $("op-pnl"); pEl.textContent = `${fmtPnl(op.pnl)} (${op.pnl_pct >= 0 ? "+" : ""}${op.pnl_pct.toFixed(2)}%)`;
    pEl.className = `sub-stat ${op.pnl > 0 ? "pos" : op.pnl < 0 ? "neg" : "neutral"}`;
    const chips = [];
    for (const [sym, q] of Object.entries(op.positions || {})) chips.push(`<span class="pos-chip ${q > 0 ? "pos" : "neg"}">${esc(sym)} ${q > 0 ? "+" : ""}${q}</span>`);
    for (const o of op.options || []) {
      const opnl = (o.mark - o.avg) * o.qty * 100;
      chips.push(`<span class="pos-chip">${o.qty}x ${esc(o.contract)} <span class="${opnl >= 0 ? "pos" : "neg"}">${fmtPnl(opnl)}</span><button data-close-opt="${esc(o.symbol)}|${o.strike}|${esc(o.kind)}|${o.qty}">×</button></span>`);
    }
    $("op-positions").innerHTML = chips.join("") || `<span class="neutral">Flat</span>`;
    $("op-positions").querySelectorAll("button[data-close-opt]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const [sym, k, kind, qty] = btn.dataset.closeOpt.split("|");
        const res = await reqJson("/api/operator/option", { symbol: sym, strike: Number(k), kind, side: "SELL", qty: Number(qty), dte: state?.selected_dte || 21 });
        $("op-msg").textContent = res.ok ? res.data.message : res.data.detail || "Err";
      })
    );
    $("op-open-orders").innerHTML = (op.open_orders || []).map((o) =>
      `<span class="pos-chip">${esc(o.tag)} ${o.side} ${o.qty} ${esc(o.symbol)}@${C.fmtPx(o.price, o.symbol)}<button data-cancel="${esc(o.symbol)}|${o.order_id}">×</button></span>`
    ).join("");
    $("op-open-orders").querySelectorAll("button[data-cancel]").forEach((btn) =>
      btn.addEventListener("click", () => { const [sym, id] = btn.dataset.cancel.split("|"); reqJson(`/api/operator/cancel/${sym}/${id}`); })
    );
    $("op-trades-list").innerHTML = (op.trades || []).map((tr) =>
      `<div class="tr-row"><span class="neutral">t${tr.tick}</span><b>${esc(tr.symbol)}</b><span class="${tr.action.includes("BUY") || tr.action === "COVER" ? "pos" : "neg"}">${esc(tr.action)} ${tr.qty}</span><span style="text-align:right">${C.fmtPx(tr.price, tr.symbol)}</span></div>`
    ).join("") || `<span class="neutral">No fills yet.</span>`;
  }

  function renderBook(book, sym) {
    $("book-imb").textContent = `IMB ${book.imbalance >= 0 ? "+" : ""}${book.imbalance.toFixed(2)}`;
    if (depthMode) { $("depth-canvas").classList.remove("hidden"); $("ladder-wrap").classList.add("hidden"); C.drawDepth($("depth-canvas"), book, sym); return; }
    $("depth-canvas").classList.add("hidden"); $("ladder-wrap").classList.remove("hidden");
    const padSlots = 8;
    const rawAsks = [...(book.asks || [])].slice(0, padSlots).reverse();
    const rawBids = [...(book.bids || [])].slice(0, padSlots);
    const maxQ = Math.max(1, ...rawAsks.map((l) => l.qty), ...rawBids.map((l) => l.qty));
    const askRows = [];
    for (let i = 0; i < padSlots - rawAsks.length; i++) askRows.push(`<div class="book-row empty"><span>—</span><span class="sz">—</span><span class="ord">—</span></div>`);
    rawAsks.forEach((l) => askRows.push(`<div class="book-row ask"><div class="bar" style="width:${(l.qty / maxQ) * 100}%"></div><span class="px">${C.fmtPx(l.price, sym)}</span><span class="sz">${l.qty}</span><span class="ord">${l.orders}</span></div>`));
    const bidRows = rawBids.map((l) => `<div class="book-row bid"><div class="bar" style="width:${(l.qty / maxQ) * 100}%"></div><span class="px">${C.fmtPx(l.price, sym)}</span><span class="sz">${l.qty}</span><span class="ord">${l.orders}</span></div>`);
    for (let i = 0; i < padSlots - rawBids.length; i++) bidRows.push(`<div class="book-row empty"><span>—</span><span class="sz">—</span><span class="ord">—</span></div>`);
    $("book-asks").innerHTML = askRows.join("");
    $("book-bids").innerHTML = bidRows.join("");
    $("book-mid-px").textContent = C.fmtPx(book.mid, sym);
    $("book-micro").textContent = `µ ${C.fmtPx(book.microprice, sym)}`;
  }

  function renderTables(s) {
    $("tbl-species").innerHTML = (s.leaderboard || []).map((r) => `<tr><td><b>${esc(r.species)}</b></td><td class="num neutral">${r.count}</td><td class="num">${fmtPnl(r.equity).replace("+", "")}</td><td class="num ${r.pnl >= 0 ? "pos" : "neg"}">${fmtPnl(r.pnl)}</td><td class="num ${r.pnl_pct >= 0 ? "pos" : "neg"}">${r.pnl_pct >= 0 ? "+" : ""}${r.pnl_pct.toFixed(2)}%</td><td class="num neutral">${r.volume.toLocaleString()}</td><td class="num ${r.liquidations > 0 ? "neg" : "neutral"}">${r.liquidations}</td></tr>`).join("");
    $("tbl-personas").innerHTML = (s.personas || []).map((r) => {
      const pos = Object.entries(r.positions || {}).slice(0, 3).map(([k, v]) => `${k}:${v}`).join(" ");
      const tl = r.tier === "frontier" ? "T3" : r.tier === "workhorse" ? "T2" : "T1";
      return `<tr><td><span class="tier-badge tier-${esc(r.tier)}">${tl}</span></td><td><b>${esc(r.handle)}</b></td><td class="neutral">${esc(r.role)}</td><td class="num ${r.pnl >= 0 ? "pos" : "neg"}">${fmtPnl(r.pnl)}</td><td class="num ${r.pnl_pct >= 0 ? "pos" : "neg"}">${r.pnl_pct >= 0 ? "+" : ""}${r.pnl_pct.toFixed(1)}%</td><td class="num neutral">${r.max_dd_pct.toFixed(1)}%</td><td class="neutral">${esc(pos || "flat")}</td><td class="num ${r.liquidations > 0 ? "neg" : "neutral"}">${r.liquidations}</td></tr>`;
    }).join("");
    $("tbl-options").innerHTML = (s.active.options || []).map((row) => `<tr>
      <td><button class="btn-mini btn-call" data-k="${row.strike}" data-kind="CALL" data-side="BUY">B1C</button><button class="btn-mini btn-close-opt" data-k="${row.strike}" data-kind="CALL" data-side="SELL">S</button></td>
      <td class="num pos">${C.fmtPx(row.call.price, s.selected)}</td><td class="num neutral">${row.call.delta.toFixed(2)}</td>
      <td class="num strike-col">${C.fmtPx(row.strike, s.selected)}</td>
      <td class="num">${row.call.iv_pct.toFixed(0)}%</td><td class="num neutral">${row.put.delta.toFixed(2)}</td>
      <td class="num neg">${C.fmtPx(row.put.price, s.selected)}</td>
      <td><button class="btn-mini btn-put" data-k="${row.strike}" data-kind="PUT" data-side="BUY">B1P</button><button class="btn-mini btn-close-opt" data-k="${row.strike}" data-kind="PUT" data-side="SELL">S</button></td>
    </tr>`).join("");
    $("tbl-options").querySelectorAll("button").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const res = await reqJson("/api/operator/option", { symbol: s.selected, strike: Number(btn.dataset.k), kind: btn.dataset.kind, side: btn.dataset.side, qty: 1, dte: s.selected_dte });
        $("opt-status").textContent = res.ok ? res.data.message : res.data.detail || "Rejected";
      })
    );
    const f = s.active.facts || {};
    $("facts-cards").innerHTML = [
      ["Excess Kurtosis", `${f.excess_kurtosis >= 0 ? "+" : ""}${f.excess_kurtosis || 0}`, f.fat_tails_pass ? "pos" : "neutral"],
      ["Vol Cluster ACF1", `${f.vol_clustering_acf1 || 0}`, f.vol_cluster_pass ? "pos" : "neutral"],
      ["Mid Return ACF1", `${f.mid_return_acf1 ?? 0}`, Math.abs(f.mid_return_acf1 || 0) < 0.15 ? "pos" : "neutral"],
      ["Trade ACF1 (Roll)", `${f.return_acf1 || 0}`, "neutral"],
      ["Roll Spread (bps)", `${f.roll_spread_bps ?? 0}`, "neutral"],
      ["Jarque-Bera", `${f.jarque_bera || 0}`, f.fat_tails_pass ? "pos" : "neutral"],
    ].map(([l, v, c]) => `<div class="fact-card"><span>${l}</span><b class="${c}">${v}</b></div>`).join("");
    const hs = $("hist-status");
    if (hs) {
      if (s.historical) {
        hs.classList.remove("hidden");
        const multi = Array.isArray(s.historical.symbols) && s.historical.symbols.length > 1 ? ` [${s.historical.symbols.join("+")}]` : "";
        hs.textContent = `${s.historical.active ? "REPLAYING" : "DONE"} ${s.historical.symbol}${multi} (${s.historical.name}): bar ${s.historical.cursor}/${s.historical.total} (${s.historical.label}) · Real $${s.historical.real_close} · Corr ${s.historical.corr} · RMSE ${s.historical.rmse_pct}%`;
      } else if (!hs.dataset.sticky) {
        hs.classList.add("hidden");
      }
    }
    $("event-list").innerHTML = (s.events || []).map((e) => `<li class="event-item"><span class="ev-tick">t${e.tick}</span><span class="ev-kind ev-${esc(e.kind)}">${esc(e.symbol)}·${esc(e.kind)}</span><span class="${e.severity === "danger" ? "neg" : e.severity === "bull" ? "pos" : ""}">${esc(e.message)}</span></li>`).join("");
    $("tape-list").innerHTML = (s.tape || []).map((fl) => `<div class="tape-row ${fl.is_liquidation ? "liq" : ""}"><b>${esc(fl.symbol)}</b><span class="${fl.side === "BUY" ? "pos" : "neg"}">${C.fmtPx(fl.price, fl.symbol)}</span><span>${fl.qty}</span><span class="${fl.is_liquidation ? "neg" : "neutral"}">${esc(fl.is_liquidation ? "LIQ" : fl.taker_species.split(" ")[0].slice(0, 6).toUpperCase())}</span></div>`).join("");
  }

  function renderForum(s) {
    const q = wireQuery.toLowerCase();
    const posts = (s.forum || []).filter((p) => {
      if (wireFilter === "SYM" && p.symbol !== s.selected) return false;
      if (wireFilter === "LLM" && p.source !== "llm") return false;
      if ((wireFilter === "BULL" || wireFilter === "BEAR") && p.stance !== wireFilter) return false;
      if (wireFilter === "NEWS" && !["wire", "rumor", "user"].includes(p.source)) return false;
      if (q && !`${p.handle} ${p.author_name} ${p.text} ${p.symbol}`.toLowerCase().includes(q)) return false;
      return true;
    });
    $("forum-list").innerHTML = posts.map((p) => {
      const isHold = !p.action_summary || p.action_summary === "HOLD";
      const cls = p.source === "wire" ? "news" : p.source === "rumor" ? "rumor" : p.source === "user" ? "user" : (isHold ? "is-hold" : "");
      const rep = p.reply_to_handle ? `<div class="post-reply">↳ replying to ${esc(p.reply_to_handle)}</div>` : "";
      const mTag = p.source === "llm" ? `<span class="tag tag-llm">LLM</span>` : "";
      return `<article class="post ${cls}">
        <div class="post-head"><div class="post-author"><b>${esc(p.author_name)}</b><span>${esc(p.handle)}</span></div>
        <div class="post-tags">${mTag}<span class="tag tag-SYM">${esc(p.symbol)}</span><span class="tag tag-${esc(p.stance)}">${esc(p.stance)}</span></div></div>
        ${rep}<div class="post-text">${esc(p.text)}</div>
        <div class="post-foot"><span class="post-action ${isHold ? "dim" : ""}">${esc(p.action_summary || p.role)}</span><span>♥ ${p.likes || 0} · t${p.tick}</span></div>
      </article>`;
    }).join("");
  }

  function drawActiveCanvases(s) {
    const res = C.drawCandles($("chart"), s.active, { ema: $("chk-ema").checked, fv: $("chk-fv").checked, vwap: $("chk-vwap").checked, collar: $("chk-collar").checked }, hoverIdx, hoverY, zoomCount);
    if (res.candle) {
      const c = res.candle;
      $("ohlc-cells").innerHTML = `<span>O <b>${C.fmtPx(c.o, s.selected)}</b></span><span>H <b>${C.fmtPx(c.h, s.selected)}</b></span><span>L <b>${C.fmtPx(c.l, s.selected)}</b></span><span>C <b class="${c.c >= c.o ? "pos" : "neg"}">${C.fmtPx(c.c, s.selected)}</b></span><span>V <b>${c.v}</b></span>`;
    }
    const mp = $("marker-pop");
    if (res.hoveredMarker) {
      const m = res.hoveredMarker;
      mp.textContent = `[t${m.tick}] ${m.kind}: ${m.label}`;
      mp.style.left = `${Math.min(Math.max(8, m.x - 40), $("chart").clientWidth - 180)}px`;
      mp.style.top = `${Math.max(6, m.y - 34)}px`;
      mp.classList.remove("hidden");
    } else mp.classList.add("hidden");

    if ($("tab-options").classList.contains("active")) C.drawSmileGex($("smile-canvas"), s.active.gex_profile, s.selected);
    if ($("tab-curves").classList.contains("active")) C.drawEquityCurves($("equity-canvas"), s.equity_curves);
    if ($("tab-analytics").classList.contains("active")) { C.renderCorrTable($("corr-table"), s.correlation); C.drawHistogram($("hist-canvas"), s.active.histogram); }
  }

  function render(s) {
    renderPresets(s.presets); renderStrip(s.tickers, s.selected); renderHeader(s);
    renderOperator(s.operator); renderBook(s.active.book, s.selected); renderTables(s);
    renderForum(s); drawActiveCanvases(s);
  }

  // Controls
  $("btn-toggle").addEventListener("click", () => reqJson("/api/control/toggle"));
  $("btn-step").addEventListener("click", () => reqJson("/api/control/step"));
  $("btn-sfx").addEventListener("click", () => { sfxOn = !sfxOn; $("btn-sfx").classList.toggle("btn-primary", sfxOn); });
  $("btn-cb").addEventListener("click", () => { const on = document.body.classList.toggle("colorblind"); C.setColorblind(on); $("btn-cb").classList.toggle("btn-primary", on); state && render(state); });
  $("btn-dens").addEventListener("click", () => { const on = document.body.classList.toggle("comfort"); $("btn-dens").textContent = on ? "Comf" : "Fit"; state && render(state); });
  $("btn-fullscreen").addEventListener("click", () => { $("workspace").classList.toggle("chart-full"); state && drawActiveCanvases(state); });
  $("btn-depth-mode").addEventListener("click", () => { depthMode = !depthMode; $("btn-depth-mode").textContent = depthMode ? "Ladder" : "Chart"; state && renderBook(state.active.book, state.selected); });
  $("sel-speed").addEventListener("change", (e) => reqJson("/api/params", { speed: Number(e.target.value) }));
  $("chk-cb").addEventListener("change", (e) => reqJson("/api/params", { circuit_breaker: e.target.checked }));
  $("chk-cal").addEventListener("change", (e) => reqJson("/api/params", { auto_calendar: e.target.checked }));
  $("chk-pure").addEventListener("change", (e) => reqJson("/api/params", { llm_only_discovery: e.target.checked }));
  ["chk-ema", "chk-fv", "chk-vwap", "chk-collar"].forEach((id) => $(id).addEventListener("change", () => state && drawActiveCanvases(state)));
  $("op-type").addEventListener("change", () => $("op-lmt").classList.toggle("hidden", $("op-type").value === "MARKET" || $("op-type").value === "IOC" || $("op-type").value === "FOK"));
  $("wire-search").addEventListener("input", (e) => { wireQuery = e.target.value; state && renderForum(state); });

  for (const [id, lbl, key] of [["sl-panic", "val-panic", "retail_panic"], ["sl-short", "val-short", "short_leverage"], ["sl-mm", "val-mm", "mm_fear"]]) {
    $(id).addEventListener("input", (e) => { const v = Number(e.target.value); $(lbl).textContent = `${v.toFixed(1)}×`; reqJson("/api/params", { [key]: v }); });
  }
  $("headline-form").addEventListener("submit", async (e) => {
    e.preventDefault(); const text = $("headline-input").value.trim(); if (!text) return;
    $("headline-input").value = ""; beep(600, 0.06);
    await reqJson("/api/disrupt", { headline: text, target: $("disrupt-target").value, mode: $("disrupt-mode").value });
  });

  document.querySelectorAll(".order-ticket button").forEach((b) =>
    b.addEventListener("click", async () => {
      const ot = $("op-type").value, val = Number($("op-lmt").value || 0);
      const body = { symbol: state?.selected || "NVDA", action: b.dataset.act, qty: Math.max(1, Number($("op-qty").value || 1)), order_type: ot };
      if (ot === "LIMIT" || ot === "IOC" || ot === "FOK") body.limit_price = val > 0 ? val : undefined;
      if (ot === "STOP") body.stop_price = val > 0 ? val : undefined;
      if (ot === "TRAILING_STOP") body.trail_pct = val > 0 ? val : 2.0;
      const res = await reqJson("/api/operator/order", body);
      $("op-msg").textContent = res.ok ? res.data.message : res.data.detail || "Rejected";
      beep(res.ok ? 720 : 190, 0.06);
    })
  );
  document.querySelectorAll(".sz-btn").forEach((b) => b.addEventListener("click", () => {
    if (!state) return;
    const eq = state.operator?.cash || 100000, px = Math.max(0.01, state.active?.price || 100);
    $("op-qty").value = Math.max(1, Math.floor((eq * Number(b.dataset.frac)) / px));
  }));
  $("btn-flatten").addEventListener("click", async () => {
    const res = await reqJson("/api/operator/flatten");
    $("op-msg").textContent = res.ok ? res.data.message : "Flatten failed";
  });
  document.querySelectorAll(".dt-btn").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".dt-btn").forEach((x) => x.classList.remove("active")); b.classList.add("active");
    $("desk-ticket").classList.toggle("hidden", b.dataset.dt !== "ticket");
    $("desk-trades").classList.toggle("hidden", b.dataset.dt !== "trades");
  }));
  document.querySelectorAll(".dte-btn").forEach((b) => b.addEventListener("click", () => selectAsset(state?.selected || "NVDA", Number(b.dataset.dte), undefined)));
  document.querySelectorAll(".tf-btn").forEach((b) => b.addEventListener("click", () => selectAsset(state?.selected || "NVDA", undefined, Number(b.dataset.tf))));
  document.querySelectorAll(".wf").forEach((b) => b.addEventListener("click", () => { wireFilter = b.dataset.wf; document.querySelectorAll(".wf").forEach((x) => x.classList.remove("active")); b.classList.add("active"); state && renderForum(state); }));
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".tab-body").forEach((x) => x.classList.remove("active"));
    t.classList.add("active"); $(`tab-${t.dataset.tab}`).classList.add("active");
    if (t.dataset.tab === "events") unreadEvents = 0;
    if (t.dataset.tab === "personas") unreadPersonas = 0;
    state && renderHeader(state); state && drawActiveCanvases(state);
  }));

  // Chart hover & wheel zoom
  $("chart").addEventListener("mousemove", (e) => {
    if (!state?.active?.candles?.length) return;
    const r = $("chart").getBoundingClientRect();
    const len = zoomCount > 0 ? Math.min(state.active.candles.length, zoomCount) : state.active.candles.length;
    const count = Math.max(len, 24);
    const idx = Math.floor(((e.clientX - r.left - 8) / (r.width - 76)) * count);
    hoverIdx = idx >= 0 && idx < len ? idx : null; hoverY = e.clientY - r.top;
    drawActiveCanvases(state);
  });
  $("chart").addEventListener("wheel", (e) => {
    if (!state?.active?.candles?.length) return;
    e.preventDefault();
    const maxLen = state.active.candles.length;
    if (zoomCount === 0) zoomCount = maxLen;
    zoomCount = Math.max(12, Math.min(maxLen, zoomCount + (e.deltaY > 0 ? 8 : -8)));
    if (zoomCount >= maxLen) zoomCount = 0;
    drawActiveCanvases(state);
  }, { passive: false });
  $("chart").addEventListener("mouseleave", () => { hoverIdx = null; hoverY = null; $("marker-pop").classList.add("hidden"); state && drawActiveCanvases(state); });
  window.addEventListener("resize", () => state && drawActiveCanvases(state));

  // Resizable split panes
  const makeResizer = (id, cssVar, invert = true) => {
    const el = $(id); let dragging = false;
    el.addEventListener("mousedown", () => { dragging = true; });
    window.addEventListener("mouseup", () => { dragging = false; });
    window.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const cur = parseInt(getComputedStyle(document.documentElement).getPropertyValue(cssVar), 10) || 280;
      const next = Math.max(220, Math.min(460, cur + (invert ? -e.movementX : e.movementX)));
      document.documentElement.style.setProperty(cssVar, `${next}px`);
      state && drawActiveCanvases(state);
    });
  };
  makeResizer("resizer-1", "--col-book", true);
  makeResizer("resizer-2", "--col-social", true);

  // Modals
  document.querySelectorAll(".modal-x").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));
  $("btn-scenarios").addEventListener("click", () => {
    $("scen-list").innerHTML = (state?.scenarios || []).map((sc) => `<div class="scen-card"><div><b>${esc(sc.title)}</b><p>${esc(sc.subtitle)} (${sc.beats} beats)</p></div><button class="btn btn-accent" data-sc="${esc(sc.id)}">Launch</button></div>`).join("");
    $("scen-list").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { reqJson(`/api/scenario/${b.dataset.sc}`); $("scen-dialog").close(); }));
    $("scen-dialog").showModal();
  });
  $("btn-api").addEventListener("click", () => $("api-dialog").showModal());
  $("btn-reset").addEventListener("click", () => { $("reset-seed").value = state?.seed || 42; $("ab-result").classList.add("hidden"); $("reset-dialog").showModal(); });
  $("btn-replay-same").addEventListener("click", () => { reqJson("/api/control/reset", { seed: state?.seed || 42 }); $("reset-dialog").close(); });
  $("btn-reset-custom").addEventListener("click", () => { reqJson("/api/control/reset", { seed: Number($("reset-seed").value || 42) }); $("reset-dialog").close(); });
  $("btn-reset-rand").addEventListener("click", () => { reqJson("/api/control/reset", { seed: Math.floor(Math.random() * 99999) }); $("reset-dialog").close(); });
  $("btn-run-ab").addEventListener("click", async () => {
    const out = $("ab-result"); out.classList.remove("hidden"); out.textContent = "Running identical seed (CB ON vs OFF)...";
    const res = await reqJson("/api/ab_compare", { seed: Number($("reset-seed").value || 42), ticks: 120, shock: "war_hormuz" });
    out.textContent = res.ok ? JSON.stringify(res.data, null, 2) : "Error running A/B test";
  });
  $("btn-hist-load").addEventListener("click", async () => {
    const hs = $("hist-status"); hs.classList.remove("hidden"); hs.dataset.sticky = "1";
    const files = [...($("hist-file").files || [])];
    if (!files.length) { hs.textContent = "Pick one or more .csv files first."; return; }
    const tpb = Number($("hist-tpb").value || 3);
    if (files.length === 1) {
      const text = await files[0].text();
      const res = await reqJson("/api/replay/load_csv", { symbol: $("hist-sym-sel").value, csv: text, ticks_per_bar: tpb, name: files[0].name });
      if (!res.ok) { hs.textContent = `CSV error: ${res.data?.detail || "invalid format"}`; return; }
      delete hs.dataset.sticky;
      hs.textContent = `Loaded ${res.data.total} bars on ${res.data.symbol}. Running!`;
      return;
    }
    const csvMap = {};
    const names = {};
    for (const f of files) {
      const stem = f.name.replace(/\.csv$/i, "").toUpperCase();
      const matched = SYMS.find((sym) => stem === sym || stem.startsWith(`${sym}_`) || stem.startsWith(`${sym}-`) || stem.includes(`_${sym}`));
      if (!matched) { hs.textContent = `CSV error: could not infer symbol from '${f.name}'. Name files like NVDA.csv or SPY_daily.csv.`; return; }
      csvMap[matched] = await f.text();
      names[matched] = f.name;
    }
    const res = await reqJson("/api/replay/load_multi_csv", { csv_map: csvMap, ticks_per_bar: tpb, names });
    if (!res.ok) { hs.textContent = `CSV error: ${res.data?.detail || "invalid format"}`; return; }
    delete hs.dataset.sticky;
    hs.textContent = `Loaded synchronized replay on ${(res.data.symbols || Object.keys(csvMap)).join(", ")}. Running!`;
  });
  $("btn-hist-stop").addEventListener("click", async () => {
    await reqJson("/api/replay/stop_csv");
    const hs = $("hist-status"); delete hs.dataset.sticky; hs.classList.add("hidden");
  });

  // Command palette (Ctrl+K)
  const openCmd = () => {
    const renderCmd = (q = "") => {
      const items = [
        ...SYMS.map((s) => ({ lbl: `Switch to ${s}`, tag: "ASSET", fn: () => selectAsset(s) })),
        ...(state?.scenarios || []).map((sc) => ({ lbl: `Scenario: ${sc.title}`, tag: "SCEN", fn: () => reqJson(`/api/scenario/${sc.id}`) })),
        ...(state?.presets || []).map((p) => ({ lbl: `Shock: ${p.title}`, tag: "SHOCK", fn: () => reqJson(`/api/shock/${p.code}`) })),
        { lbl: "Open LLM Router", tag: "MODAL", fn: () => $("btn-llm").click() },
        { lbl: "Toggle Fullscreen Chart", tag: "VIEW", fn: () => $("btn-fullscreen").click() },
        { lbl: "Pause / Resume", tag: "CTRL", fn: () => reqJson("/api/control/toggle") },
      ].filter((it) => it.lbl.toLowerCase().includes(q.toLowerCase()));
      $("cmd-list").innerHTML = items.map((it, i) => `<button class="cmd-item" data-ci="${i}"><span>${esc(it.lbl)}</span><span class="neutral">${it.tag}</span></button>`).join("");
      $("cmd-list").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { items[Number(b.dataset.ci)].fn(); $("cmd-dialog").close(); }));
    };
    $("cmd-input").value = ""; renderCmd(); $("cmd-input").oninput = (e) => renderCmd(e.target.value);
    $("cmd-dialog").showModal(); $("cmd-input").focus();
  };
  $("btn-cmd").addEventListener("click", openCmd);

  // LLM Router Modal
  const dlg = $("llm-dialog");
  const updateList = (ms) => { $("model-list").innerHTML = (ms || []).map((m) => `<option value="${esc(m)}"></option>`).join(""); };
  $("btn-llm").addEventListener("click", () => {
    const l = state?.llm || {};
    $("llm-url").value = l.base_url || "https://atlas-oracle.taila132ca.ts.net/v1";
    $("llm-fast").value = l.model_fast || "atlas-main-v5";
    $("llm-work").value = l.model_workhorse || "atlas-main-v5";
    $("llm-front").value = l.model_frontier || "atlas-main-v5";
    $("llm-interval").value = l.min_interval_sec || 8.0;
    $("llm-conc").value = l.max_concurrency || 1;
    $("llm-max-calls").value = l.max_calls_session ?? 80;
    $("llm-max-tokens").value = l.max_tokens_session ?? 80000;
    $("llm-event-only").checked = l.event_only !== false;
    $("llm-enabled").checked = l.configured ? Boolean(l.enabled) : true;
    $("llm-save-env").checked = !l.configured;
    $("llm-key").value = "";
    updateList(l.discovered_models);
    $("llm-stats").textContent = `Configured: ${l.configured ? "YES" : "NO (paste key!)"} | Mode: ${l.event_only !== false ? "ECO Event-Only (0 idle burn)" : "Paced"} | Auto-pauses when sim paused/tab closed\nBudget: ${l.budget_calls_used || 0}/${l.max_calls_session ?? 80} calls · ${(l.budget_tokens_used || 0).toLocaleString()}/${(l.max_tokens_session ?? 80000).toLocaleString()} tok (~$${l.est_cost_usd || 0})\nOK: ${l.calls_ok || 0} (T1:${l.tier_counts?.fast||0} T2:${l.tier_counts?.workhorse||0} T3:${l.tier_counts?.frontier||0}) | Err: ${l.calls_err || 0} | Avg: ${l.avg_latency_ms || 0}ms${l.last_error ? ` | Last: ${l.last_error}` : ""}`;
    dlg.showModal();
  });
  $("btn-reset-budget").addEventListener("click", async () => {
    const res = await reqJson("/api/llm/reset_budget");
    if (res.ok && state) { state.llm = res.data; renderHeader(state); $("llm-stats").textContent = "Budget counters reset to 0."; }
  });
  $("llm-key").addEventListener("input", () => {
    if ($("llm-key").value.trim()) $("llm-enabled").checked = true;
  });
  $("btn-probe").addEventListener("click", async () => {
    const cfg = { base_url: $("llm-url").value.trim() }; const k = $("llm-key").value.trim(); if (k) cfg.api_key = k;
    $("llm-stats").textContent = "Probing /models...";
    const cRes = await reqJson("/api/llm/config", cfg);
    if (!cRes.ok) { $("llm-stats").textContent = `Config error: ${cRes.data?.detail || "failed"}`; return; }
    const res = await reqJson("/api/llm/probe"); const ms = res.data?.models || []; updateList(ms);
    $("llm-stats").textContent = ms.length ? `Discovered ${ms.length} models:\n${ms.slice(0, 14).join(", ")}${ms.length > 14 ? " ..." : ""}` : `0 models (${res.data?.last_error || "check URL/key"})`;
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
    if (state) { state.llm = res.data; renderHeader(state); }
    dlg.close();
  });

  // Shortcuts
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openCmd(); return; }
    if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;
    if (e.code === "Space") { e.preventDefault(); reqJson("/api/control/toggle"); }
    else if (e.key === "/") { e.preventDefault(); $("headline-input").focus(); }
    else if (e.key.toLowerCase() === "f") { $("btn-fullscreen").click(); }
    else if (e.key >= "1" && e.key <= "9") selectAsset(SYMS[Number(e.key) - 1]);
    else if (e.key === "0") selectAsset(SYMS[9]);
  });

  connectWS();
})();
