(() => {
  const state = {
    latest: null,
    history: null,
    selectedBrands: new Set(),
    seriesFilter: "all",
    packFilter: "all",
    priceMode: "pure",
    hktvTier: "standard",
    officialOnly: false,
    inStockOnly: true,
    searchQuery: "",
    activeTab: "leaderboard",
    chart: null,
  };

  const escapeHtml = (str) =>
    String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  const fmtHKD = (val, decimals = 2) =>
    val === null || val === undefined || Number.isNaN(Number(val))
      ? "—"
      : `HK$${Number(val).toFixed(decimals)}`;

  function formatTimestamp(iso) {
    if (!iso) return { date: "—", time: "—" };
    const m = String(iso).match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/);
    if (m) return { date: m[1], time: `${m[2]} HKT` };
    return { date: String(iso), time: "" };
  }

  function recalcShipping(item) {
    const rules = (state.latest && state.latest.shipping_rules) || {};
    const rule = rules[item.merchant_key];
    if (!rule) {
      return {
        fee: item.shipping_fee_applied,
        reached: item.free_shipping_reached,
        gap: item.free_shipping_gap,
        deliveredUnit: item.unit_price_delivered,
        note: item.shipping_note || "",
      };
    }

    if (item.merchant_key === "hktvmall" && rule.tiers) {
      const threshold = Number(rule.tiers[state.hktvTier] ?? rule.delivery_threshold ?? 288);
      const fee = state.hktvTier === "o2o" ? 0 : Number(rule.delivery_fee ?? 40);
      const reached = item.effective_total_price >= threshold;
      const appliedFee = reached ? 0 : fee;
      const gap = reached ? 0 : Math.max(0, threshold - item.effective_total_price);
      const deliveredUnit = item.total_pieces ? (item.effective_total_price + appliedFee) / item.total_pieces : null;
      return { fee: appliedFee, reached, gap, deliveredUnit, note: rule.note || "" };
    }

    if (rule.delivery_threshold === null || rule.delivery_threshold === undefined) {
      return { fee: null, reached: null, gap: null, deliveredUnit: null, note: rule.note || "門市自取／視商戶運費" };
    }
    const threshold = Number(rule.delivery_threshold);
    const fee = Number(rule.delivery_fee ?? 0);
    const reached = item.effective_total_price >= threshold;
    const appliedFee = reached ? 0 : fee;
    const gap = reached ? 0 : Math.max(0, threshold - item.effective_total_price);
    const deliveredUnit = item.total_pieces ? (item.effective_total_price + appliedFee) / item.total_pieces : null;
    return { fee: appliedFee, reached, gap, deliveredUnit, note: rule.note || "" };
  }

  function dealBadgeClass(code) {
    switch (code) {
      case "atl_deal":
        return "bg-rose-100 text-rose-700 border-rose-200";
      case "great_deal":
        return "bg-emerald-100 text-emerald-700 border-emerald-200";
      case "normal":
        return "bg-amber-100 text-amber-800 border-amber-200";
      case "expensive":
        return "bg-slate-100 text-slate-600 border-slate-200";
      default:
        return "bg-slate-100 text-slate-600 border-slate-200";
    }
  }

  function originBadge(origin) {
    if (origin === "hk_official") return `<span class="inline-block text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-100">行貨</span>`;
    if (origin === "parallel") return `<span class="inline-block text-[10px] px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-100">水貨</span>`;
    return `<span class="inline-block text-[10px] px-1.5 py-0.5 rounded bg-slate-50 text-slate-500 border border-slate-200">未標註</span>`;
  }

  function packBadge(pack) {
    return pack === "case"
      ? `<span class="inline-block text-[10px] px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-100">原箱/多包</span>`
      : `<span class="inline-block text-[10px] px-1.5 py-0.5 rounded bg-slate-50 text-slate-600 border border-slate-200">單包</span>`;
  }

  function renderKPIs() {
    const kpi = state.latest.kpi || {};
    const dt = formatTimestamp(kpi.last_updated_hkt);
    document.getElementById("header-updated").textContent = `更新：${dt.date} ${dt.time}`;
    document.getElementById("kpi-lowest-price").textContent =
      kpi.lowest_unit_price != null ? `$${Number(kpi.lowest_unit_price).toFixed(2)}/片` : "--";
    document.getElementById("kpi-lowest-detail").textContent =
      kpi.lowest_brand ? `${kpi.lowest_brand} • ${kpi.lowest_merchant}` : "暫無有效數據";
    document.getElementById("kpi-alert-count").textContent = kpi.deal_alert_count ?? 0;
    document.getElementById("kpi-valid-count").textContent = kpi.valid_sku_count ?? 0;
    document.getElementById("kpi-model-count").textContent = `涵蓋 ${kpi.canonical_model_count ?? 0} 個標準型號`;
    document.getElementById("kpi-updated-time").textContent = dt.time || "--";
    document.getElementById("kpi-updated-date").textContent = dt.date || "--";
    document.getElementById("tab-count-valid").textContent = (state.latest.items || []).length;
    document.getElementById("tab-count-review").textContent = (state.latest.needs_review_items || []).length;
  }

  function renderPlatformHealth() {
    const bar = document.getElementById("platform-health-bar");
    const statuses = state.latest.platform_statuses || [];
    bar.innerHTML = statuses
      .map((p, idx) => {
        const dot =
          p.status === "success"
            ? "bg-emerald-500"
            : p.status === "degraded"
            ? "bg-amber-400"
            : "bg-red-500";
        const border =
          p.status === "success"
            ? "border-emerald-200 bg-emerald-50/50 hover:bg-emerald-50"
            : p.status === "degraded"
            ? "border-amber-200 bg-amber-50/50 hover:bg-amber-50"
            : "border-red-200 bg-red-50/50 hover:bg-red-50";
        return `<button data-pidx="${idx}" class="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-full border transition cursor-pointer ${border}">
          <span class="w-2 h-2 rounded-full ${dot}"></span>
          <span class="font-medium text-slate-800">${escapeHtml(p.display_name)}</span>
          <span class="text-slate-500 tabular-nums">(${p.item_count})</span>
        </button>`;
      })
      .join("");

    bar.querySelectorAll("button[data-pidx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = statuses[Number(btn.dataset.pidx)];
        document.getElementById("pm-title").textContent = `${p.display_name}（Tier ${p.tier}）`;
        const statusLabel = p.status === "success" ? "🟢 正常" : p.status === "degraded" ? "🟡 降級" : "🔴 失敗";
        document.getElementById("pm-body").innerHTML = `
          <div><span class="font-semibold">狀態：</span>${statusLabel}</div>
          <div><span class="font-semibold">有效 L 碼貼身片數：</span>${p.item_count} 筆</div>
          <div><span class="font-semibold">HTTP 狀態碼：</span>${p.http_status ?? "—"}</div>
          <div><span class="font-semibold">耗時：</span>${p.duration_sec ?? 0} 秒</div>
          <div class="bg-slate-50 border border-slate-200 rounded-lg p-2.5 text-xs text-slate-600 mt-2">
            ${escapeHtml(p.note || "無額外訊息")}
          </div>`;
        document.getElementById("platform-modal").classList.remove("hidden");
      });
    });
  }

  function buildFilterControls() {
    const items = state.latest.items || [];
    const brandsMap = new Map();
    const seriesMap = new Map();
    items.forEach((it) => {
      brandsMap.set(it.brand_key, it.brand_display);
      seriesMap.set(`${it.brand_key}::${it.series_key}`, `${it.brand_display} — ${it.series_display}`);
    });

    const pillBox = document.getElementById("brand-pills");
    const makePill = (key, label, active) =>
      `<button data-brand="${escapeHtml(key)}" class="text-xs px-3 py-1.5 rounded-full border transition cursor-pointer ${
        active ? "pill-active border-blue-700" : "bg-white border-slate-300 text-slate-700 hover:bg-slate-50"
      }">${escapeHtml(label)}</button>`;

    let html = makePill("__ALL__", "全部品牌", state.selectedBrands.size === 0);
    for (const [bkey, bname] of brandsMap.entries()) {
      html += makePill(bkey, bname, state.selectedBrands.has(bkey));
    }
    pillBox.innerHTML = html;
    pillBox.querySelectorAll("button[data-brand]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.brand;
        if (key === "__ALL__") {
          state.selectedBrands.clear();
        } else if (state.selectedBrands.has(key)) {
          state.selectedBrands.delete(key);
        } else {
          state.selectedBrands.add(key);
        }
        buildFilterControls();
        renderListings();
      });
    });

    const seriesSel = document.getElementById("filter-series");
    const curVal = state.seriesFilter;
    seriesSel.innerHTML = `<option value="all">全部系列</option>`;
    for (const [skey, sname] of seriesMap.entries()) {
      const opt = document.createElement("option");
      opt.value = skey;
      opt.textContent = sname;
      if (skey === curVal) opt.selected = true;
      seriesSel.appendChild(opt);
    }
  }

  function getFilteredItems() {
    const items = (state.latest.items || []).map((it) => ({
      ...it,
      shipCalc: recalcShipping(it),
    }));

    const q = state.searchQuery.trim().toLowerCase();
    const filtered = items.filter((it) => {
      if (state.selectedBrands.size > 0 && !state.selectedBrands.has(it.brand_key)) return false;
      if (state.seriesFilter !== "all" && `${it.brand_key}::${it.series_key}` !== state.seriesFilter) return false;
      if (state.packFilter !== "all" && it.pack_type !== state.packFilter) return false;
      if (state.officialOnly && it.origin_type !== "hk_official") return false;
      if (state.inStockOnly && !it.in_stock) return false;
      if (q) {
        const hay = `${it.raw_title} ${it.brand_display} ${it.series_display} ${it.merchant_name} ${it.promo_note}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => {
      if (state.priceMode === "delivered") {
        const av = a.shipCalc.deliveredUnit ?? 9999;
        const bv = b.shipCalc.deliveredUnit ?? 9999;
        return av - bv;
      }
      if (state.priceMode === "total") {
        return a.effective_total_price - b.effective_total_price;
      }
      return (a.unit_price_pure ?? 9999) - (b.unit_price_pure ?? 9999);
    });
    return filtered;
  }

  function renderShippingTag(ship) {
    if (ship.reached === null || ship.reached === undefined) {
      return `<span class="text-[11px] text-slate-500">門市自取／視商戶運費</span>`;
    }
    if (ship.reached) {
      return `<span class="text-[11px] text-emerald-600 font-medium">✅ 已達免運門檻</span>`;
    }
    return `<span class="text-[11px] text-amber-700">差 $${ship.gap.toFixed(0)} 免運（單買+$${ship.fee.toFixed(0)}）</span>`;
  }

  function renderListings() {
    const rows = getFilteredItems();
    document.getElementById("filtered-summary").textContent = `顯示 ${rows.length} 項結果`;

    const tbody = document.getElementById("table-body");
    const mobile = document.getElementById("mobile-cards");

    if (rows.length === 0) {
      tbody.innerHTML = `<tr><td colspan="10" class="py-10 text-center text-slate-400">沒有符合條件的商品，請放寬篩選條件。</td></tr>`;
      mobile.innerHTML = `<div class="bg-white rounded-xl border border-slate-200 p-8 text-center text-slate-400 text-sm">沒有符合條件的商品</div>`;
      return;
    }

    tbody.innerHTML = rows
      .map((it, i) => {
        const lookupNote = it.piece_source === "lookup_table"
          ? `<span class="block text-[10px] text-amber-600" title="由標準片數對照表補全">查表補全</span>`
          : "";
        const deliveredTxt = it.shipCalc.deliveredUnit != null
          ? `$${it.shipCalc.deliveredUnit.toFixed(2)}`
          : `<span class="text-slate-400 text-xs">自取為主</span>`;
        const promoBlock = it.promo_note
          ? `<div class="text-xs text-blue-700 font-medium">${escapeHtml(it.promo_note)}</div>`
          : "";
        const oosTag = it.in_stock ? "" : `<span class="ml-1 text-[10px] px-1.5 py-0.5 rounded bg-red-100 text-red-700">缺貨</span>`;

        return `<tr class="hover:bg-blue-50/30 transition">
          <td class="py-3 px-3 text-slate-400 font-semibold tabular-nums">${i + 1}</td>
          <td class="py-3 px-3 whitespace-nowrap">
            <span class="inline-block text-xs font-semibold px-2 py-0.5 rounded-full border ${dealBadgeClass(it.deal_code)}">${escapeHtml(it.deal_rating)}</span>
          </td>
          <td class="py-3 px-3 max-w-xs">
            <a href="${escapeHtml(it.url)}" target="_blank" rel="noopener noreferrer" class="font-medium text-slate-900 hover:text-blue-700 hover:underline leading-snug">
              ${escapeHtml(it.raw_title)}
            </a>${oosTag}
            <div class="flex flex-wrap items-center gap-1 mt-1">
              <span class="text-[11px] text-slate-500">${escapeHtml(it.brand_display)} · ${escapeHtml(it.series_display)}</span>
              ${packBadge(it.pack_type)}
            </div>
          </td>
          <td class="py-3 px-3 whitespace-nowrap">
            <div class="font-medium text-slate-800">${escapeHtml(it.merchant_name)}</div>
            <div class="mt-0.5">${originBadge(it.origin_type)}</div>
          </td>
          <td class="py-3 px-3 text-right font-semibold tabular-nums whitespace-nowrap">${fmtHKD(it.effective_total_price)}</td>
          <td class="py-3 px-3 text-right tabular-nums whitespace-nowrap">${it.total_pieces} 片${lookupNote}</td>
          <td class="py-3 px-3 text-right font-extrabold text-emerald-700 text-base tabular-nums whitespace-nowrap">$${it.unit_price_pure.toFixed(2)}</td>
          <td class="py-3 px-3 text-right tabular-nums whitespace-nowrap text-slate-700">${deliveredTxt}</td>
          <td class="py-3 px-3 max-w-[220px]">
            ${promoBlock}
            <div>${renderShippingTag(it.shipCalc)}</div>
          </td>
          <td class="py-3 px-3 text-center whitespace-nowrap">
            <button data-cid="${escapeHtml(it.canonical_id)}" class="btn-chart text-xs px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-blue-100 text-slate-700 hover:text-blue-800 transition cursor-pointer">
              📈 走勢
            </button>
          </td>
        </tr>`;
      })
      .join("");

    mobile.innerHTML = rows
      .map((it, i) => {
        const deliveredTxt = it.shipCalc.deliveredUnit != null ? `$${it.shipCalc.deliveredUnit.toFixed(2)}/片` : "視商戶運費";
        return `<div class="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-2">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-xs font-bold text-slate-400">#${i + 1}</span>
              <span class="text-[11px] font-semibold px-2 py-0.5 rounded-full border ${dealBadgeClass(it.deal_code)}">${escapeHtml(it.deal_rating)}</span>
              ${originBadge(it.origin_type)} ${packBadge(it.pack_type)}
            </div>
            <div class="text-right shrink-0">
              <div class="text-lg font-extrabold text-emerald-700 tabular-nums leading-tight">$${it.unit_price_pure.toFixed(2)}<span class="text-xs font-normal text-slate-500">/片</span></div>
            </div>
          </div>
          <a href="${escapeHtml(it.url)}" target="_blank" rel="noopener noreferrer" class="block text-sm font-semibold text-slate-900 hover:text-blue-700 leading-snug">
            ${escapeHtml(it.raw_title)}
          </a>
          <div class="flex flex-wrap items-center justify-between text-xs text-slate-600 gap-2">
            <span>${escapeHtml(it.merchant_name)} · ${fmtHKD(it.effective_total_price)} / ${it.total_pieces}片</span>
            <span>連運費：${deliveredTxt}</span>
          </div>
          ${it.promo_note ? `<div class="text-xs text-blue-700 font-medium">${escapeHtml(it.promo_note)}</div>` : ""}
          <div class="flex items-center justify-between pt-1">
            <div>${renderShippingTag(it.shipCalc)}</div>
            <button data-cid="${escapeHtml(it.canonical_id)}" class="btn-chart text-xs px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700">📈 走勢</button>
          </div>
        </div>`;
      })
      .join("");

    document.querySelectorAll(".btn-chart").forEach((btn) => {
      btn.addEventListener("click", () => openHistoryModal(btn.dataset.cid));
    });
  }

  function renderReviewItems() {
    const box = document.getElementById("review-list");
    const items = state.latest.needs_review_items || [];
    if (items.length === 0) {
      box.innerHTML = `<div class="py-8 text-center text-emerald-600">🎉 目前無任何待審核異常項目！</div>`;
      return;
    }
    box.innerHTML = items
      .map(
        (it) => `<div class="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <a href="${escapeHtml(it.url)}" target="_blank" rel="noopener noreferrer" class="font-medium text-slate-900 hover:underline">${escapeHtml(it.raw_title)}</a>
            <div class="text-xs text-slate-500 mt-0.5">${escapeHtml(it.merchant_name)} · 原價 ${fmtHKD(it.raw_price)} · 片數：${it.total_pieces ?? "未知"}</div>
          </div>
          <span class="self-start sm:self-center text-xs px-2.5 py-1 rounded-full bg-amber-100 text-amber-800 border border-amber-200">${escapeHtml(it.review_reason || "needs_review")}</span>
        </div>`
      )
      .join("");
  }

  function openHistoryModal(canonicalId) {
    const seriesAll = (state.history && state.history.series) || {};
    const keys = Object.keys(seriesAll);
    const modal = document.getElementById("history-modal");
    const sel = document.getElementById("history-model-select");
    modal.classList.remove("hidden");

    if (keys.length === 0) {
      document.getElementById("history-hint").textContent = "暫無歷史價格數據";
      return;
    }

    sel.innerHTML = keys
      .map((k) => `<option value="${escapeHtml(k)}">${escapeHtml(seriesAll[k].display_name || k)}</option>`)
      .join("");
    const activeCid = canonicalId && seriesAll[canonicalId] ? canonicalId : keys[0];
    sel.value = activeCid;
    drawHistoryChart(activeCid);
  }

  function drawHistoryChart(cid) {
    const s = ((state.history && state.history.series) || {})[cid];
    if (!s) return;

    const labels = s.points.map((p) => p.date);
    const prices = s.points.map((p) => Number(p.min_unit_price));
    const atlLine = labels.map(() => Number(s.atl_price));
    const targetLine = labels.map(() => Number(s.target_price));

    document.getElementById("history-stats").innerHTML = `
      <span class="px-2 py-1 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200 font-semibold">ATL $${Number(s.atl_price).toFixed(2)}</span>
      <span class="px-2 py-1 rounded-lg bg-blue-50 text-blue-700 border border-blue-200 font-semibold">7日均 $${Number(s.avg_7d).toFixed(2)}</span>
      <span class="px-2 py-1 rounded-lg bg-rose-50 text-rose-700 border border-rose-200 font-semibold">目標 $${Number(s.target_price).toFixed(2)}</span>
    `;

    document.getElementById("history-hint").textContent =
      s.points.length <= 1
        ? "目前僅有 1 日快照數據；每日自動抓取後將顯示完整折線走勢。"
        : `共記錄 ${s.points.length} 日最低單片價數據（已剔除待審核及缺貨項目）。`;

    const ctx = document.getElementById("history-chart").getContext("2d");
    if (state.chart) state.chart.destroy();
    state.chart = new Chart(ctx, {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "當日最低純每片價 (HK$)",
            data: prices,
            borderColor: "#2563eb",
            backgroundColor: "rgba(37, 99, 235, 0.12)",
            tension: 0.25,
            fill: true,
            pointRadius: 5,
          },
          {
            label: "歷史最低線 (ATL)",
            data: atlLine,
            borderColor: "#059669",
            borderDash: [6, 4],
            pointRadius: 0,
            fill: false,
          },
          {
            label: "目標心理價位",
            data: targetLine,
            borderColor: "#e11d48",
            borderDash: [4, 4],
            pointRadius: 0,
            fill: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: $${Number(ctx.parsed.y).toFixed(2)}/片`,
            },
          },
        },
        scales: {
          y: {
            beginAtZero: false,
            ticks: { callback: (v) => `$${Number(v).toFixed(2)}` },
          },
        },
      },
    });
  }

  function bindEvents() {
    document.getElementById("filter-series").addEventListener("change", (e) => {
      state.seriesFilter = e.target.value;
      renderListings();
    });
    document.getElementById("filter-pack").addEventListener("change", (e) => {
      state.packFilter = e.target.value;
      renderListings();
    });
    document.getElementById("filter-price-mode").addEventListener("change", (e) => {
      state.priceMode = e.target.value;
      renderListings();
    });
    document.getElementById("filter-hktv-tier").addEventListener("change", (e) => {
      state.hktvTier = e.target.value;
      renderListings();
    });
    document.getElementById("filter-search").addEventListener("input", (e) => {
      state.searchQuery = e.target.value;
      renderListings();
    });
    document.getElementById("filter-official-only").addEventListener("change", (e) => {
      state.officialOnly = e.target.checked;
      renderListings();
    });
    document.getElementById("filter-instock-only").addEventListener("change", (e) => {
      state.inStockOnly = e.target.checked;
      renderListings();
    });

    const tabLb = document.getElementById("tab-leaderboard");
    const tabRv = document.getElementById("tab-review");
    const viewLb = document.getElementById("view-leaderboard");
    const viewRv = document.getElementById("view-review");

    tabLb.addEventListener("click", () => {
      viewLb.classList.remove("hidden");
      viewRv.classList.add("hidden");
      tabLb.className = "px-4 py-2.5 text-sm font-bold border-b-2 border-blue-600 text-blue-700 cursor-pointer";
      tabRv.className = "px-4 py-2.5 text-sm font-medium border-b-2 border-transparent text-slate-500 hover:text-slate-800 cursor-pointer";
    });
    tabRv.addEventListener("click", () => {
      viewRv.classList.remove("hidden");
      viewLb.classList.add("hidden");
      tabRv.className = "px-4 py-2.5 text-sm font-bold border-b-2 border-amber-500 text-amber-700 cursor-pointer";
      tabLb.className = "px-4 py-2.5 text-sm font-medium border-b-2 border-transparent text-slate-500 hover:text-slate-800 cursor-pointer";
    });

    document.getElementById("pm-close").addEventListener("click", () => {
      document.getElementById("platform-modal").classList.add("hidden");
    });
    document.getElementById("platform-modal").addEventListener("click", (e) => {
      if (e.target.id === "platform-modal") e.target.classList.add("hidden");
    });

    document.getElementById("open-history-btn").addEventListener("click", () => openHistoryModal());
    document.getElementById("hm-close").addEventListener("click", () => {
      document.getElementById("history-modal").classList.add("hidden");
    });
    document.getElementById("history-modal").addEventListener("click", (e) => {
      if (e.target.id === "history-modal") e.target.classList.add("hidden");
    });
    document.getElementById("history-model-select").addEventListener("change", (e) => drawHistoryChart(e.target.value));
  }

  async function init() {
    try {
      const [latestRes, historyRes] = await Promise.all([
        fetch("data/latest.json", { cache: "no-store" }),
        fetch("data/history.json", { cache: "no-store" }),
      ]);
      if (!latestRes.ok) throw new Error(`無法載入 latest.json (HTTP ${latestRes.status})`);
      if (!historyRes.ok) throw new Error(`無法載入 history.json (HTTP ${historyRes.status})`);
      state.latest = await latestRes.json();
      state.history = await historyRes.json();

      renderKPIs();
      renderPlatformHealth();
      buildFilterControls();
      renderListings();
      renderReviewItems();
      bindEvents();
    } catch (err) {
      const box = document.getElementById("load-error");
      box.textContent = `載入數據失敗：${err.message}。請確認透過 HTTP 伺服器開啟（例如 python -m http.server 8080 --directory docs）。`;
      box.classList.remove("hidden");
    }
  }

  init();
})();
