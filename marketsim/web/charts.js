window.MSCharts = (() => {
  let colorblind = false;
  const setColorblind = (on) => { colorblind = Boolean(on); };
  const upCol = () => (colorblind ? "#38bdf8" : "#22c55e");
  const dnCol = () => (colorblind ? "#f97316" : "#ef4444");
  const upFill = (a = 0.24) => (colorblind ? `rgba(56,189,248,${a})` : `rgba(34,197,94,${a})`);
  const dnFill = (a = 0.24) => (colorblind ? `rgba(249,115,22,${a})` : `rgba(239,68,68,${a})`);

  // Standardized price formatting: BTC 0dp, GOLD/equities/oil/bonds strictly 2dp!
  const fmtPx = (n, sym = "") => {
    const v = Number(n || 0);
    const isBtc = sym === "BTC" || v >= 15000;
    return `$${v.toLocaleString("en-US", { minimumFractionDigits: isBtc ? 0 : 2, maximumFractionDigits: isBtc ? 0 : 2 })}`;
  };

  function prep(canvas) {
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 12 || rect.height < 12) return null;
    const dpr = window.devicePixelRatio || 1;
    const tw = Math.floor(rect.width * dpr), th = Math.floor(rect.height * dpr);
    if (canvas.width !== tw || canvas.height !== th) { canvas.width = tw; canvas.height = th; }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);
    return { ctx, W: rect.width, H: rect.height };
  }

  function sparkSvg(vals, isUp) {
    if (!vals || vals.length < 2) return "";
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const sp = Math.max(0.001, hi - lo);
    const pts = vals.map((v, i) => `${((i / (vals.length - 1)) * 46).toFixed(1)},${(15 - ((v - lo) / sp) * 13).toFixed(1)}`).join(" ");
    return `<svg class="spark" viewBox="0 0 46 16" width="46" height="16"><polyline fill="none" stroke="${isUp ? upCol() : dnCol()}" stroke-width="1.4" points="${pts}"/></svg>`;
  }

  function drawCandles(canvas, a, opts, hoverIdx, hoverY, zoom = 0) {
    const p = prep(canvas);
    if (!p || !a?.candles?.length) return { candle: null, hoveredMarker: null };
    const { ctx, W, H } = p;
    const all = a.candles;
    const viewCount = zoom > 0 ? Math.max(12, Math.min(all.length, zoom)) : all.length;
    const candles = all.slice(-viewCount);

    const padL = 8, padR = 68, padT = 34, padB = 18;
    const volH = Math.max(28, H * 0.16);
    const plotW = W - padL - padR, plotH = H - padT - padB - volH - 6;

    const realPts = Array.isArray(a.real_series) ? a.real_series : [];
    let minP = Infinity, maxP = -Infinity, maxV = 1;
    for (const c of candles) {
      minP = Math.min(minP, c.l, opts.fv ? c.fv : c.l, opts.vwap ? c.vwap : c.l);
      maxP = Math.max(maxP, c.h, opts.fv ? c.fv : c.h, opts.vwap ? c.vwap : c.h);
      if (c.v > maxV) maxV = c.v;
    }
    for (const rp of realPts) {
      const rv = typeof rp === "number" ? rp : rp?.r;
      if (Number.isFinite(rv) && rv > 0) { minP = Math.min(minP, rv); maxP = Math.max(maxP, rv); }
    }
    if (opts.collar && a.collar) { minP = Math.min(minP, a.collar[0]); maxP = Math.max(maxP, a.collar[1]); }
    if (a.op_entry) { minP = Math.min(minP, a.op_entry); maxP = Math.max(maxP, a.op_entry); }
    const span = Math.max(a.price * 0.008, maxP - minP);
    minP -= span * 0.09; maxP += span * 0.09;

    const yOf = (val) => padT + ((maxP - val) / (maxP - minP)) * plotH;
    const pOf = (y) => maxP - ((y - padT) / plotH) * (maxP - minP);
    const count = Math.max(candles.length, 24);
    const step = plotW / count;
    const bodyW = Math.max(2, step * 0.62);
    const xOf = (i) => padL + i * step + step * 0.5;
    const ly = yOf(a.price);

    ctx.strokeStyle = "rgba(30,41,59,0.52)"; ctx.fillStyle = "#64748b";
    ctx.font = "10px ui-monospace, Consolas, monospace";
    for (let g = 0; g <= 5; g++) {
      const val = minP + ((maxP - minP) * g) / 5;
      const y = yOf(val);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
      if (Math.abs(y - ly) >= 14) ctx.fillText(fmtPx(val, a.symbol), W - padR + 5, y + 3);
    }

    if (opts.collar && a.collar) {
      ctx.save(); ctx.strokeStyle = dnFill(0.5); ctx.setLineDash([4, 4]);
      for (const b of a.collar) { ctx.beginPath(); ctx.moveTo(padL, yOf(b)); ctx.lineTo(W - padR, yOf(b)); ctx.stroke(); }
      ctx.restore();
    }

    const volBase = H - padB;
    candles.forEach((c, i) => {
      const x = xOf(i), vh = (c.v / maxV) * volH;
      const isUp = c.c >= c.o;
      ctx.fillStyle = isUp ? upFill(0.24) : dnFill(0.24);
      ctx.fillRect(x - bodyW / 2, volBase - vh, bodyW, vh);
      ctx.strokeStyle = isUp ? upCol() : dnCol(); ctx.fillStyle = isUp ? upCol() : dnCol();
      ctx.beginPath(); ctx.moveTo(x, yOf(c.h)); ctx.lineTo(x, yOf(c.l)); ctx.stroke();
      const yO = yOf(c.o), yC = yOf(c.c);
      ctx.fillRect(x - bodyW / 2, Math.min(yO, yC), bodyW, Math.max(1.5, Math.abs(yC - yO)));
    });

    const line = (getter, color, w = 1.25, dash = []) => {
      ctx.save(); ctx.strokeStyle = color; ctx.lineWidth = w; ctx.setLineDash(dash);
      ctx.beginPath();
      candles.forEach((c, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(getter(c))) : ctx.lineTo(xOf(i), yOf(getter(c)))));
      ctx.stroke(); ctx.restore();
    };
    if (opts.ema) { line((c) => c.ema9, "rgba(192,132,252,0.8)", 1.15); line((c) => c.ema21, "rgba(148,163,184,0.65)", 1.1); }
    if (opts.vwap) line((c) => c.vwap, "rgba(56,189,248,0.88)", 1.35);
    if (opts.fv && !realPts.length) line((c) => c.fv, "rgba(245,158,11,0.92)", 1.45, [5, 4]);

    // Real-vs-Sim overlay during historical CSV replay
    if (realPts.length > 0 && candles.length > 0) {
      const mapped = [];
      const firstT = candles[0].t0;
      const lastT = candles[candles.length - 1].t1;
      const byCandle = new Map();
      for (const rp of realPts) {
        const rv = typeof rp === "number" ? rp : rp?.r;
        const rt = typeof rp === "number" ? null : rp?.t;
        if (!Number.isFinite(rv) || rv <= 0) continue;
        if (rt === null || rt === undefined) continue;
        if (rt < firstT || rt > lastT + 2) continue;
        let idx = candles.findIndex((c) => rt >= c.t0 && rt <= c.t1);
        if (idx === -1) {
          idx = rt > lastT ? candles.length - 1 : candles.findIndex((c) => c.t1 >= rt);
        }
        if (idx >= 0) byCandle.set(idx, rv);
      }
      if (byCandle.size > 0) {
        for (const idx of [...byCandle.keys()].sort((x, y) => x - y)) {
          mapped.push({ x: xOf(idx), y: yOf(byCandle.get(idx)), r: byCandle.get(idx) });
        }
      } else {
        const tail = realPts.slice(-candles.length);
        const startIdx = candles.length - tail.length;
        tail.forEach((rp, i) => {
          const rv = typeof rp === "number" ? rp : rp?.r;
          if (Number.isFinite(rv) && rv > 0) mapped.push({ x: xOf(startIdx + i), y: yOf(rv), r: rv });
        });
      }
      if (mapped.length >= 2) {
        ctx.save();
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 1.9;
        ctx.setLineDash([6, 3]);
        ctx.beginPath();
        mapped.forEach((pt, i) => (i === 0 ? ctx.moveTo(pt.x, pt.y) : ctx.lineTo(pt.x, pt.y)));
        ctx.stroke();
        ctx.setLineDash([]);
        const tip = mapped[mapped.length - 1];
        ctx.fillStyle = "#f59e0b";
        ctx.strokeStyle = "#06090e";
        ctx.lineWidth = 1.4;
        ctx.beginPath(); ctx.arc(tip.x, tip.y, 3.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        ctx.restore();
      }
      // Compact Real-vs-Sim corner legend pill
      const realPx = Number.isFinite(a.real_close) ? a.real_close : (mapped.length ? mapped[mapped.length - 1].r : a.price);
      const rs = a.real_stats || {};
      const corrTxt = Number.isFinite(rs.corr) ? rs.corr.toFixed(2) : "—";
      const rmseTxt = Number.isFinite(rs.rmse_pct) ? `${rs.rmse_pct.toFixed(2)}%` : "—";
      const legend = `REAL ${fmtPx(realPx, a.symbol)} · SIM ${fmtPx(a.price, a.symbol)} · corr ${corrTxt} · RMSE ${rmseTxt}`;
      ctx.save();
      ctx.font = "bold 9.5px ui-monospace, Consolas, monospace";
      const tw = ctx.measureText(legend).width;
      const lx = padL + 4, lyPill = 6;
      ctx.fillStyle = "rgba(6, 9, 14, 0.88)";
      ctx.strokeStyle = "rgba(245, 158, 11, 0.72)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(lx, lyPill, tw + 14, 17, 4);
      else ctx.rect(lx, lyPill, tw + 14, 17);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#fbbf24";
      ctx.fillText(legend, lx + 7, lyPill + 11.5);
      ctx.restore();
    }

    // Live @operator Avg Entry line + floating PnL tag right on chart!
    if (a.op_entry && a.op_shares) {
      const ey = yOf(a.op_entry);
      const opPnl = (a.price - a.op_entry) * a.op_shares;
      ctx.save(); ctx.strokeStyle = "#38bdf8"; ctx.lineWidth = 1.3; ctx.setLineDash([6, 3]);
      ctx.beginPath(); ctx.moveTo(padL, ey); ctx.lineTo(W - padR, ey); ctx.stroke(); ctx.restore();
      const tag = `ENTRY ${a.op_shares > 0 ? "+" : ""}${a.op_shares} (${opPnl >= 0 ? "+" : "-"}$${Math.abs(opPnl).toFixed(0)})`;
      ctx.fillStyle = opPnl >= 0 ? "rgba(22,101,52,0.92)" : "rgba(153,27,27,0.92)";
      ctx.fillRect(padL + 6, Math.max(padT + 2, ey - 16), Math.min(180, tag.length * 6.2 + 8), 15);
      ctx.fillStyle = "#fff"; ctx.font = "bold 9px ui-monospace, Consolas, monospace";
      ctx.fillText(tag, padL + 10, Math.max(padT + 12, ey - 5));
    }

    // Event markers (deduped, lifted above tall candle wicks with dark pill backing + hover hit detection!)
    let lastLabelX = -999, hoveredMarker = null;
    const seen = new Set();
    for (const m of a.markers || []) {
      const idx = candles.findIndex((c) => m.tick >= c.t0 && m.tick <= c.t1 + 2);
      if (idx === -1 || seen.has(idx)) continue;
      seen.add(idx);
      const isHalt = m.kind === "HALT";
      const wickY = yOf(candles[idx].h);
      const x = xOf(idx);
      const y = Math.max(isHalt ? 21 : 18, wickY - (isHalt ? 15 : 12));
      ctx.save();
      ctx.fillStyle = m.color;
      ctx.strokeStyle = "#06090e";
      ctx.lineWidth = 1.4;
      ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      if (hoverIdx !== null && Math.abs(idx - hoverIdx) <= 1) hoveredMarker = { ...m, x, y };
      if (x - lastLabelX >= 52 || isHalt) {
        const lbl = m.label.slice(0, 8);
        ctx.font = "bold 8.5px ui-monospace, Consolas, monospace";
        const tw = ctx.measureText(lbl).width;
        const pw = tw + 8, ph = 12;
        const px = Math.max(padL, Math.min(W - padR - pw - 2, x - pw / 2));
        const py = Math.max(2, y - ph - 5);
        ctx.fillStyle = "rgba(6, 9, 14, 0.90)";
        ctx.strokeStyle = m.color;
        ctx.lineWidth = 0.9;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(px, py, pw, ph, 3);
        else ctx.rect(px, py, pw, ph);
        ctx.fill(); ctx.stroke();
        ctx.fillStyle = isHalt ? "#fecaca" : m.color;
        ctx.fillText(lbl, px + 4, py + 8.8);
        lastLabelX = x;
      }
      ctx.restore();
    }

    // Live price dashed line + right-axis pill
    ctx.save(); ctx.strokeStyle = "rgba(226,232,240,0.22)"; ctx.setLineDash([2, 3]);
    ctx.beginPath(); ctx.moveTo(padL, ly); ctx.lineTo(W - padR, ly); ctx.stroke(); ctx.restore();
    ctx.fillStyle = a.change_pct >= 0 ? upCol() : dnCol();
    ctx.fillRect(W - padR + 2, ly - 8, padR - 4, 16);
    ctx.fillStyle = "#04070b"; ctx.font = "bold 9.5px ui-monospace, Consolas, monospace";
    ctx.fillText(fmtPx(a.price, a.symbol), W - padR + 5, ly + 3);

    let activeCandle = candles[candles.length - 1];
    if (hoverIdx !== null && candles[hoverIdx]) {
      const hx = xOf(hoverIdx);
      ctx.save(); ctx.strokeStyle = "rgba(148,163,184,0.35)"; ctx.setLineDash([3, 3]);
      ctx.beginPath(); ctx.moveTo(hx, padT); ctx.lineTo(hx, volBase); ctx.stroke();
      if (hoverY !== null && hoverY >= padT && hoverY <= padT + plotH) {
        ctx.beginPath(); ctx.moveTo(padL, hoverY); ctx.lineTo(W - padR, hoverY); ctx.stroke();
        ctx.fillStyle = "#334155"; ctx.fillRect(W - padR + 2, hoverY - 7, padR - 4, 14);
        ctx.fillStyle = "#f8fafc"; ctx.font = "9.5px ui-monospace, Consolas, monospace";
        ctx.fillText(fmtPx(pOf(hoverY), a.symbol), W - padR + 5, hoverY + 3);
      }
      ctx.restore();
      activeCandle = candles[hoverIdx];
    }
    return { candle: activeCandle, hoveredMarker, visibleCount: candles.length };
  }

  function drawDepth(canvas, book, sym = "") {
    const p = prep(canvas); if (!p || !book) return;
    const { ctx, W, H } = p;
    const bids = book.depth_bids || [], asks = book.depth_asks || [];
    if (!bids.length && !asks.length) return;
    const allP = [...bids, ...asks].map((d) => d.p);
    const minP = Math.min(...allP), maxP = Math.max(...allP);
    const maxC = Math.max(1, ...bids.map((d) => d.cum), ...asks.map((d) => d.cum));
    const span = Math.max(0.01, maxP - minP);
    const xOf = (px) => 6 + ((px - minP) / span) * (W - 12);
    const yOf = (cum) => H - 14 - (cum / maxC) * (H - 22);
    const plot = (pts, stroke, fill) => {
      if (!pts.length) return;
      ctx.beginPath(); ctx.moveTo(xOf(pts[0].p), H - 14);
      pts.forEach((pt) => ctx.lineTo(xOf(pt.p), yOf(pt.cum)));
      ctx.lineTo(xOf(pts[pts.length - 1].p), H - 14); ctx.closePath();
      ctx.fillStyle = fill; ctx.fill(); ctx.strokeStyle = stroke; ctx.lineWidth = 1.5;
      ctx.beginPath(); pts.forEach((pt, i) => (i === 0 ? ctx.moveTo(xOf(pt.p), yOf(pt.cum)) : ctx.lineTo(xOf(pt.p), yOf(pt.cum)))); ctx.stroke();
    };
    plot(bids, upCol(), upFill(0.24)); plot(asks, dnCol(), dnFill(0.24));
    ctx.fillStyle = "#64748b"; ctx.font = "9px ui-monospace, Consolas, monospace";
    ctx.fillText(fmtPx(minP, sym), 6, H - 3); ctx.fillText(fmtPx(book.mid, sym), W / 2 - 20, H - 3); ctx.fillText(fmtPx(maxP, sym), W - 52, H - 3);
    ctx.fillText(`${Math.round(maxC)}`, 4, 10); ctx.fillText(`${Math.round(maxC / 2)}`, 4, H / 2);
  }

  function drawSmileGex(canvas, prof, sym = "") {
    const p = prep(canvas); if (!p || !prof?.length) return;
    const { ctx, W, H } = p;
    const padL = 26, padR = 24, padT = 16, padB = 18;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const maxG = Math.max(0.2, ...prof.map((r) => Math.abs(r.gex_m)));
    const minIV = Math.min(...prof.map((r) => r.iv_pct)) - 3, maxIV = Math.max(...prof.map((r) => r.iv_pct)) + 3;
    const bw = plotW / prof.length;
    prof.forEach((r, i) => {
      const cx = padL + i * bw + bw / 2, midY = padT + plotH / 2;
      const bh = (Math.abs(r.gex_m) / maxG) * (plotH * 0.42);
      ctx.fillStyle = r.gex_m >= 0 ? upFill(0.45) : dnFill(0.45);
      ctx.fillRect(cx - bw * 0.28, r.gex_m >= 0 ? midY - bh : midY, bw * 0.56, bh);
      ctx.fillStyle = "#64748b"; ctx.font = "8.5px ui-monospace, Consolas, monospace";
      ctx.fillText(fmtPx(r.strike, sym), cx - 18, H - 4);
    });
    ctx.strokeStyle = "#38bdf8"; ctx.lineWidth = 1.8; ctx.beginPath();
    prof.forEach((r, i) => { const cx = padL + i * bw + bw / 2, y = padT + ((maxIV - r.iv_pct) / Math.max(1, maxIV - minIV)) * plotH; i === 0 ? ctx.moveTo(cx, y) : ctx.lineTo(cx, y); });
    ctx.stroke();
    ctx.fillStyle = "#38bdf8"; ctx.font = "9px ui-monospace, Consolas, monospace"; ctx.fillText("IV Smile", padL, 10);
    ctx.fillStyle = "#94a3b8"; ctx.fillText("GEX Bars", W - 54, 10);
  }

  function drawEquityCurves(canvas, curves) {
    const p = prep(canvas); if (!p || !curves?.length) return;
    const { ctx, W, H } = p;
    const series = [["operator", "#38bdf8", "YOU"], ["spy", "#94a3b8", "SPY"], ["citadel", upCol(), "Citadel"], ["swf", "#f59e0b", "SWF"], ["viktor", dnCol(), "Viktor"], ["chad", "#c084fc", "Chad"]];
    let lo = -1, hi = 1;
    for (const pt of curves) for (const [k] of series) { lo = Math.min(lo, pt[k]); hi = Math.max(hi, pt[k]); }
    const padL = 8, padR = 46, padT = 18, padB = 14;
    const yOf = (v) => padT + ((hi - v) / Math.max(0.5, hi - lo)) * (H - padT - padB);
    const xOf = (i) => padL + (i / Math.max(1, curves.length - 1)) * (W - padL - padR);
    ctx.strokeStyle = "rgba(148,163,184,0.2)"; ctx.beginPath(); ctx.moveTo(padL, yOf(0)); ctx.lineTo(W - padR, yOf(0)); ctx.stroke();
    ctx.font = "9px ui-monospace, Consolas, monospace";
    const step = Math.max(66, (W - padL - padR) / series.length);
    series.forEach(([k, col, lbl], idx) => {
      ctx.strokeStyle = col; ctx.lineWidth = k === "operator" ? 2.2 : 1.3; ctx.beginPath();
      curves.forEach((pt, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(pt[k])) : ctx.lineTo(xOf(i), yOf(pt[k]))));
      ctx.stroke();
      const last = curves[curves.length - 1][k]; ctx.fillStyle = col;
      ctx.fillText(`${lbl} ${last >= 0 ? "+" : ""}${last.toFixed(1)}%`, padL + idx * step, 11);
    });
  }

  function drawHistogram(canvas, hist) {
    const p = prep(canvas); if (!p || !hist?.length) return;
    const { ctx, W, H } = p;
    const maxC = Math.max(1, ...hist.map((b) => b.count)), bw = W / hist.length;
    hist.forEach((b, i) => {
      const h = (b.count / maxC) * (H - 18);
      ctx.fillStyle = b.label.startsWith("-") ? dnFill(0.58) : upFill(0.58);
      ctx.fillRect(i * bw + 1, H - 14 - h, Math.max(2, bw - 2), h);
    });
    ctx.strokeStyle = "rgba(245,158,11,0.85)"; ctx.lineWidth = 1.4; ctx.beginPath();
    const mid = hist.length / 2;
    for (let i = 0; i < hist.length; i++) {
      const z = (i + 0.5 - mid) / (hist.length * 0.21);
      const y = H - 14 - Math.exp(-0.5 * z * z) * (H - 22) * 0.72;
      i === 0 ? ctx.moveTo(i * bw + bw / 2, y) : ctx.lineTo(i * bw + bw / 2, y);
    }
    ctx.stroke();
    ctx.fillStyle = "#64748b"; ctx.font = "9px ui-monospace, Consolas, monospace";
    ctx.fillText(hist[0].label, 2, H - 3); ctx.fillText("vs Gaussian", W / 2 - 26, H - 3); ctx.fillText(hist[hist.length - 1].label, W - 34, H - 3);
  }

  function renderCorrTable(el, corr) {
    if (!el || !corr?.symbols?.length) return;
    const syms = corr.symbols;
    let html = `<tr><th></th>${syms.map((s) => `<th>${s}</th>`).join("")}</tr>`;
    corr.matrix.forEach((row, r) => {
      html += `<tr><th>${syms[r]}</th>` + row.map((v) => {
        const bg = v >= 0 ? upFill(Math.min(0.65, Math.abs(v) * 0.65)) : dnFill(Math.min(0.65, Math.abs(v) * 0.65));
        return `<td style="background:${bg}">${v.toFixed(1)}</td>`;
      }).join("") + `</tr>`;
    });
    el.innerHTML = html;
  }

  function drawMacroChart(canvas, history) {
    if (!canvas || !history || history.length < 2) return;
    const p = prep(canvas); if (!p) return;
    const { ctx, W: w, H: h } = p;
    const padL = 42, padR = 14, padT = 18, padB = 18;
    const cw = w - padL - padR, ch = h - padT - padB;
    const series = [
      { key: "gdp_growth", lbl: "GDP%", col: "#22c55e" },
      { key: "inflation", lbl: "CPI%", col: "#f59e0b" },
      { key: "unemployment", lbl: "Unemp%", col: "#38bdf8" },
      { key: "policy_rate", lbl: "Rate%", col: "#a78bfa" },
    ];
    const all = history.flatMap((r) => series.map((s) => Number(r[s.key] ?? 0)));
    const minV = Math.min(0, ...all), maxV = Math.max(6, ...all), range = Math.max(1, maxV - minV);
    const xAt = (i) => padL + (i / Math.max(1, history.length - 1)) * cw;
    const yAt = (v) => padT + ((maxV - v) / range) * ch;
    ctx.strokeStyle = "rgba(148,163,184,.12)"; ctx.lineWidth = 1; ctx.font = "9px ui-monospace, Consolas, monospace"; ctx.fillStyle = "#8b9bb0";
    for (let g = 0; g <= 4; g++) {
      const val = minV + (g / 4) * range, y = yAt(val);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
      ctx.fillText(val.toFixed(1) + "%", 4, y + 3);
    }
    series.forEach((s, si) => {
      ctx.strokeStyle = s.col; ctx.lineWidth = 1.75; ctx.beginPath();
      history.forEach((r, i) => {
        const x = xAt(i), y = yAt(Number(r[s.key] ?? 0));
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.fillStyle = s.col;
      ctx.fillText(`${s.lbl} ${Number(history[history.length - 1][s.key] ?? 0).toFixed(1)}%`, padL + si * 94, 11);
    });
  }

  function drawTimelines(canvas, tl) {
    if (!canvas || !tl?.branches?.length) return;
    const p = prep(canvas); if (!p) return;
    const { ctx, W: w, H: h } = p;
    const padL = 46, padR = 14, padT = 18, padB = 18;
    const cw = w - padL - padR, ch = h - padT - padB;
    const cols = ["#94a3b8", "#22c55e", "#38bdf8", "#ef4444"];
    const all = tl.branches.flatMap((b) => b.series.map((pt) => pt.spy_pct));
    const minV = Math.min(-2, ...all), maxV = Math.max(2, ...all), range = Math.max(1, maxV - minV);
    const yAt = (v) => padT + ((maxV - v) / range) * ch;
    ctx.strokeStyle = "rgba(148,163,184,.14)"; ctx.font = "9px ui-monospace, Consolas, monospace"; ctx.fillStyle = "#8b9bb0";
    for (let g = 0; g <= 4; g++) {
      const val = minV + (g / 4) * range, y = yAt(val);
      ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
      ctx.fillText((val >= 0 ? "+" : "") + val.toFixed(1) + "%", 4, y + 3);
    }
    const legStep = Math.max(90, cw / Math.max(1, tl.branches.length));
    tl.branches.forEach((b, bi) => {
      const col = cols[bi % cols.length];
      ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.beginPath();
      b.series.forEach((pt, i) => {
        const x = padL + (i / Math.max(1, b.series.length - 1)) * cw, y = yAt(pt.spy_pct);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.fillStyle = col;
      ctx.fillText(`${b.label.split(" ")[0].slice(0, 8)} ${b.spy_pct >= 0 ? "+" : ""}${b.spy_pct.toFixed(1)}%`, padL + bi * legStep, 11);
    });
  }

  function drawButterfly(canvas, bf) {
    if (!canvas || !bf?.curve?.length) return;
    const p = prep(canvas); if (!p) return;
    const { ctx, W: w, H: h } = p;
    const padL = 50, padR = 14, padT = 18, padB = 18;
    const cw = w - padL - padR, ch = h - padT - padB;
    const all = bf.curve.flatMap((c) => [c.nvda_diff_bps, c.spy_diff_bps]);
    const maxAbs = Math.max(10, ...all.map((x) => Math.abs(x)));
    const yAt = (v) => padT + ((maxAbs - v) / (2 * maxAbs)) * ch;
    ctx.strokeStyle = "rgba(148,163,184,.25)"; ctx.beginPath(); ctx.moveTo(padL, yAt(0)); ctx.lineTo(w - padR, yAt(0)); ctx.stroke();
    ctx.font = "9px ui-monospace, Consolas, monospace"; ctx.fillStyle = "#8b9bb0";
    ctx.fillText(`+${maxAbs.toFixed(0)}bp`, 4, padT + 6);
    ctx.fillText("0bp", 16, yAt(0) + 3);
    ctx.fillText(`-${maxAbs.toFixed(0)}bp`, 4, h - padB);
    [["nvda_diff_bps", "NVDA Δbps", "#f59e0b"], ["spy_diff_bps", "SPY Δbps", "#38bdf8"]].forEach(([k, lbl, col], idx) => {
      ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.beginPath();
      bf.curve.forEach((pt, i) => {
        const x = padL + (i / Math.max(1, bf.curve.length - 1)) * cw, y = yAt(pt[k]);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
      ctx.fillStyle = col;
      ctx.fillText(`${lbl}: ${bf.curve[bf.curve.length - 1][k]}`, padL + idx * 140, 11);
    });
  }

  function drawNetworkGraph(canvas, banks, companies, cohorts, edges) {
    if (!canvas) return;
    const p = prep(canvas); if (!p) return;
    const { ctx, W: w, H: h } = p;
    const pos = {};
    const placeRow = (items, y, padX = 54) => {
      items.forEach((it, i) => {
        const x = items.length === 1 ? w / 2 : padX + (i / (items.length - 1)) * (w - padX * 2);
        pos[it.id] = { id: it.id, x, y, label: it.label, color: it.color, bad: it.bad };
      });
    };
    placeRow([{ id: "cb", label: "Central Bank", color: "#a78bfa" }, { id: "gov", label: "Treasury", color: "#38bdf8" }], 34, w * 0.28);
    placeRow((banks || []).map((b) => ({ id: b.bank_id, label: b.name.split(" ")[0], color: b.failed ? "#ef4444" : (b.confidence < 50 ? "#f59e0b" : "#22c55e"), bad: b.failed })), h * 0.44, w * 0.16);
    const bot = [
      ...(companies || []).map((c) => ({ id: c.symbol, label: c.symbol, color: c.bankrupt ? "#ef4444" : "#94a3b8", bad: c.bankrupt })),
      ...(cohorts || []).map((c) => ({ id: `hh_${c.cohort_id}`, label: `HH:${c.cohort_id[0].toUpperCase()}`, color: "#64748b" })),
    ];
    placeRow(bot, h - 34, 42);
    ctx.lineCap = "round";
    for (const e of edges || []) {
      const a = pos[e.source], b = pos[e.target];
      if (!a || !b) continue;
      ctx.strokeStyle = e.stress ? "rgba(239,68,68,0.78)" : (e.kind === "loan" ? "rgba(245,158,11,0.45)" : e.kind === "bonds" ? "rgba(56,189,248,0.4)" : "rgba(148,163,184,0.32)");
      ctx.lineWidth = Math.max(1, Math.min(4.5, (e.weight_b || 1) / 38));
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    ctx.font = "bold 9px ui-monospace, Consolas, monospace";
    ctx.textAlign = "center";
    for (const n of Object.values(pos)) {
      ctx.fillStyle = "#0b1220";
      ctx.strokeStyle = n.color;
      ctx.lineWidth = n.bad ? 2.5 : 1.6;
      ctx.beginPath(); ctx.arc(n.x, n.y, n.id.startsWith("bank_") || n.id === "cb" || n.id === "gov" ? 13 : 9, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = n.bad ? "#fca5a5" : "#e2e8f0";
      ctx.fillText(n.label, n.x, n.y + (n.y < h / 2 ? -18 : 22));
    }
    ctx.textAlign = "left";
  }

  function drawSankey(canvas, flows) {
    if (!canvas) return;
    const p = prep(canvas); if (!p) return;
    const { ctx, W: w, H: h } = p;
    const list = (flows || []).slice(0, 14);
    if (!list.length) {
      ctx.fillStyle = "#64748b"; ctx.font = "11px ui-monospace, Consolas, monospace";
      ctx.fillText("Waiting for closed-loop sector journal flows...", 16, h / 2);
      return;
    }
    const sources = [...new Set(list.map((f) => f.source))];
    const targets = [...new Set(list.map((f) => f.target))];
    const srcTotals = Object.fromEntries(sources.map((s) => [s, list.filter((f) => f.source === s).reduce((a, b) => a + b.amount_m, 0)]));
    const dstTotals = Object.fromEntries(targets.map((t) => [t, list.filter((f) => f.target === t).reduce((a, b) => a + b.amount_m, 0)]));
    const palette = { Households: "#22c55e", Firms: "#38bdf8", Banks: "#f59e0b", "Central Bank": "#a78bfa", Treasury: "#f472b6", Traders: "#94a3b8", Exchange: "#64748b" };
    const padX = 110, padY = 18, usableH = h - padY * 2;
    const layoutCol = (names, totals) => {
      const tot = Math.max(1, names.reduce((a, n) => a + totals[n], 0));
      let y = padY;
      const out = {};
      names.forEach((n) => {
        const bh = Math.max(14, (totals[n] / tot) * usableH - 6);
        out[n] = { y, h: bh, cur: y, total: totals[n] };
        y += bh + 6;
      });
      return out;
    };
    const L = layoutCol(sources, srcTotals);
    const R = layoutCol(targets, dstTotals);
    for (const f of list) {
      const s = L[f.source], t = R[f.target];
      if (!s || !t) continue;
      const sh = Math.max(2, (f.amount_m / Math.max(1, s.total)) * s.h);
      const th = Math.max(2, (f.amount_m / Math.max(1, t.total)) * t.h);
      const y0 = s.cur + sh / 2, y1 = t.cur + th / 2;
      s.cur += sh; t.cur += th;
      const col = palette[f.source] || "#64748b";
      ctx.strokeStyle = col + "66";
      ctx.lineWidth = Math.max(2, (sh + th) / 2);
      ctx.beginPath();
      ctx.moveTo(padX + 10, y0);
      ctx.bezierCurveTo(w * 0.45, y0, w * 0.55, y1, w - padX - 10, y1);
      ctx.stroke();
    }
    ctx.font = "bold 9.5px ui-monospace, Consolas, monospace";
    for (const n of sources) {
      const b = L[n];
      ctx.fillStyle = palette[n] || "#64748b"; ctx.fillRect(padX, b.y, 10, b.h);
      ctx.fillStyle = "#e2e8f0"; ctx.textAlign = "right";
      ctx.fillText(`${n} $${b.total.toFixed(0)}M`, padX - 8, b.y + b.h / 2 + 3);
    }
    for (const n of targets) {
      const b = R[n];
      ctx.fillStyle = palette[n] || "#64748b"; ctx.fillRect(w - padX - 10, b.y, 10, b.h);
      ctx.fillStyle = "#e2e8f0"; ctx.textAlign = "left";
      ctx.fillText(`${n} $${b.total.toFixed(0)}M`, w - padX + 8, b.y + b.h / 2 + 3);
    }
    ctx.textAlign = "left";
  }

  return { fmtPx, sparkSvg, setColorblind, drawCandles, drawDepth, drawSmileGex, drawEquityCurves, drawHistogram, renderCorrTable, drawMacroChart, drawTimelines, drawButterfly, drawNetworkGraph, drawSankey };
})();
