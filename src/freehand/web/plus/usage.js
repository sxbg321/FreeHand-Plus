import { cnyMoney } from "./money.js";

export async function render(body, sid, ui) {
  const { tr, request, post, active, button, textBox, actions, select, text, disclosure } = ui;

  // Spending through the period as one rising line: what was spent by each day, each session counted whole on the
  // day it was last used (by month for all time). A shape of the spending, not an invoice.
  const money = (n) => n > 0 && n < 0.01 ? "<$0.01"
    : `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  function usageBuckets(found, period) {
    const byMonth = period === "year";
    const key = (t) => { const d = new Date(t * 1000);
      return byMonth ? `${d.getFullYear()}-${d.getMonth()}` : d.toDateString(); };
    const buckets = [], now = new Date();
    const name = (d) => d.toLocaleDateString(undefined, byMonth ? { month: "short" }
      : { month: "short", day: "numeric" });
    if (byMonth) {                                  // the whole year, the months still to come drawn empty
      for (let m = 0; m < 12; m++) { const d = new Date(now.getFullYear(), m, 1);
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    } else {
      const days = period === "week" ? 7 : now.getDate();
      for (let i = days - 1; i >= 0; i--) { const d = new Date(now); d.setDate(now.getDate() - i);
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    }
    const at = new Map(buckets.map((b) => [b.key, b]));
    for (const s of found) {
      const b = at.get(key(s.updated));
      if (b) b.cost += s.cost || 0;
    }
    let sum = 0;
    for (const b of buckets) { sum += b.cost; b.total = sum; }
    return buckets;
  }
  // a bar for each day (each month, for the year), each painted as the bars of the README's benchmark chart; the
  // hovered one says what was spent then and by then
  // How much of each plan is left, for the services that report it (/api/workbench/limits). Every service is drawn
  // the same way from the same shape; one that needs a program this machine lacks says which.
  function planLimits(items, again) {
    const box = el("div", "usage-limits");
    const until = (t) => {
      const mins = Math.max(0, Math.round((t * 1000 - Date.now()) / 60000)), d = Math.floor(mins / 1440);
      const h = Math.floor(mins % 1440 / 60), m = mins % 60;
      const span = d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
      return tr(`Resets in ${span}`, `${span} 后重置`);
    };
    const name = (w) => w.minutes >= 10080 ? tr("Weekly limit", "每周限额")
      : w.minutes >= 1440 ? tr(`${Math.round(w.minutes / 1440)}-day limit`, `${Math.round(w.minutes / 1440)} 天限额`)
        : w.minutes ? tr(`${Math.round(w.minutes / 60)}h limit`, `${Math.round(w.minutes / 60)} 小时限额`)
          : tr("Limit", "限额");
    for (const item of items) {
      const group = el("div", "usage-limit-group"), head = el("div", "usage-limit-head");
      head.append(el("b", "", item.name));
      if (item.plan) head.append(el("span", "plan", item.plan));
      group.append(head);
      if (item.state === "ok") {
        for (const w of item.windows) {
          const left = Math.round(100 - w.used_percent), row = el("div", "usage-limit"), what = el("div", "what");
          what.append(el("b", "", name(w)), el("span", "", w.resets_at ? until(w.resets_at) : ""));
          const ring = el("span", "ring" + (left <= 10 ? " low" : ""));
          ring.style.setProperty("--left", String(left));
          ring.setAttribute("aria-hidden", "true");
          row.append(what, el("span", "left", tr(`${left}% left`, `剩余 ${left}%`)), ring);
          group.append(row);
        }
      } else {
        const missing = item.state === "missing", hint = el("div", "usage-limit-hint");
        hint.append(text(missing ? tr(`${item.name} reports what is left of a plan only through the ${item.source}, `
          + "which is not installed on this computer. Install it and sign in to see your limits here.",
          `${item.name} 只通过 ${item.source} 提供订阅的剩余额度，而这台电脑尚未安装。安装并登录后即可在这里查看。`)
          : item.state === "signed_out" ? tr(`The ${item.source} is installed but not signed in.`,
            `${item.source} 已安装但尚未登录。`)
            : tr(`The ${item.source} could not report your limits.`, `${item.source} 未能返回额度。`)
              + (item.detail ? ` ${item.detail}` : "")));
        const steps = el("div", "steps");
        for (const command of missing ? [item.install, item.login] : [item.login]) {
          if (command) steps.append(el("code", "", command));
        }
        if (missing && item.can_install) {
          steps.append(button(tr("Install Codex CLI…", "安装 Codex CLI…"), async () => {
            // the button only asks; what will run is spelled out, and nothing runs until the person agrees
            const yes = await confirmDialog(tr("Install the Codex CLI?", "安装 Codex CLI？"),
              tr(`Freehand will run “${item.install}” on this computer. That downloads OpenAI's Codex command-line `
                + "program from the npm registry and installs it for your user account, next to your other global "
                + "npm programs. Nothing else is changed, and Freehand does not read Codex's sign-in. Afterwards, "
                + `run “${item.login}” in a terminal to sign in. You can remove it later with `
                + "“npm uninstall -g @openai/codex”.",
              `Freehand 将在这台电脑上运行“${item.install}”：从 npm 仓库下载 OpenAI 的 Codex 命令行程序，并安装到`
                + "你的用户账号下（与其他全局 npm 程序放在一起）。不会改动其他内容，Freehand 也不会读取 Codex 的登录"
                + `信息。安装后请在终端运行“${item.login}”登录。之后可用“npm uninstall -g @openai/codex”卸载。`),
              tr("Install", "安装"));
            if (!yes) return;
            const done = await post("limits-install", { service: item.id, confirm: true });
            if (!done.ok) toast(tr("Codex CLI was not installed.", "Codex CLI 未能安装。")
              + (done.detail ? ` ${done.detail}` : ""));
            await again();
          }, "ink"));
        }
        steps.append(button(tr("Check again", "重新检查"), again));
        hint.append(steps);
        group.append(hint);
      }
      const foot = el("p", "lede fine-print", item.state === "ok"
        ? tr(`Reported by the ${item.source} for the account it is signed in to. `,
          `由 ${item.source} 按其登录的账号报告。`) : "");
      if (item.manage) {
        const link = el("a", "", tr("Manage usage ↗", "管理用量 ↗"));
        link.href = item.manage; link.target = "_blank"; link.rel = "noopener noreferrer";
        foot.append(link);
      }
      group.append(foot);
      box.append(group);
    }
    return box;
  }

  function usageChart(found, period, fmtMoney = money) {
    const buckets = usageBuckets(found, period), n = buckets.length;
    const top = Math.max(...buckets.map((b) => b.cost), 0.01);
    const chart = el("div", "usage-chart");
    chart.setAttribute("role", "img");
    chart.setAttribute("aria-label", tr("Estimated cost over time", "预估费用随时间变化"));
    const plot = el("div", "plot"), hits = el("div", "hits"), tip = el("div", "usage-tip");
    const centre = (i) => (i + 0.5) / n * 100;
    const heights = buckets.map((b) => b.cost > 0 ? b.cost / top * 100 : 0);
    const show = (i) => {
      [...hits.children].forEach((slot, k) => slot.classList.toggle("on", k === i));
      const at = centre(i), { label, total } = buckets[i];
      tip.style.left = `${at}%`;
      tip.style.bottom = `calc(${heights[i]}% + 12px)`;
      tip.style.transform = `translateX(${-at}%)`;                  // the first and last stay inside the card
      tip.replaceChildren(el("span", "", label), el("b", "", fmtMoney(buckets[i].cost)),
        el("span", "", tr(`${fmtMoney(total)} to date`, `累计 ${fmtMoney(total)}`)));
      chart.classList.add("reading");
    };
    buckets.forEach((b, i) => {
      const slot = el("div"), bar = el("div", "bar");
      if (heights[i]) { bar.style.height = `${heights[i]}%`; slot.append(bar); } else slot.classList.add("none");
      bar.style.animationDelay = `${Math.min(i * 12, 300)}ms`;
      slot.addEventListener("mouseenter", () => show(i));
      hits.append(slot);
    });
    hits.addEventListener("mouseleave", () => {
      chart.classList.remove("reading");
      for (const slot of hits.children) slot.classList.remove("on");
    });
    plot.append(hits, tip);
    const axis = el("div", "axis");
    for (const i of n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...buckets.keys()]) {
      const label = el("span", "", buckets[i].label);
      label.style.left = `${centre(i)}%`;
      label.style.transform = `translateX(${-centre(i)}%)`;
      axis.append(label);
    }
    chart.append(plot, axis);
    return chart;
  }
  // each model's share of the cost as a stretch of one ring, the ring itself the logo's colours all the way round
  // (yellow at the top, through orange, red, pink and violet, to blue and cyan), parted by a thin gap between
  // models; the total in its middle, a legend beside it, and pointing at either picks out both
  const SPECTRUM = ["#ffc42e", "#ff8a2a", "#ff4a4a", "#ff4d8d", "#d43dd0", "#7a4dff", "#3a78ff", "#22c3f3"];
  const hue = (t) => {
    const x = Math.min(Math.max(t, 0), 1) * (SPECTRUM.length - 1), i = Math.min(Math.floor(x), SPECTRUM.length - 2);
    const rgb = (c) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16));
    const [from, to] = [rgb(SPECTRUM[i]), rgb(SPECTRUM[i + 1])];
    return `rgb(${from.map((v, k) => Math.round(v + (to[k] - v) * (x - i))).join(" ")})`;
  };
  function modelRing(models, cost, fmtMoney = money) {
    const box = el("div", "usage-models"), figure = el("div", "usage-ring"), legend = el("div", "usage-legend");
    const paint = el("div", "paint"), ranked = [...models].sort((a, b) => b[1].cost - a[1].cost);
    const middle = el("div", "middle"), centre = (big, small) => middle.replaceChildren(el("b", "", big),
      el("span", "", small));
    const whole = () => centre(fmtMoney(cost), tr(`${ranked.length} model${ranked.length === 1 ? "" : "s"}`,
      `${ranked.length} 个模型`));
    // where each priced model's stretch starts and ends, as fractions of the way round
    const spans = [];
    let at = 0;
    for (const [, m] of ranked) {
      const part = cost > 0 ? m.cost / cost : 0;
      spans.push(part > 0 ? [at, at + part] : null);
      at += part;
    }
    const parts = spans.filter(Boolean).length, gap = parts > 1 ? 2.5 : 0;
    const draw = (k) => {
      const stops = [];
      spans.forEach((span, i) => {
        if (!span) return;
        const [start, end] = span.map((t) => t * 360), from = start + gap / 2, to = Math.max(end - gap / 2, from);
        const shade = (c) => k === null || k === i ? c : `color-mix(in srgb, ${c} 22%, transparent)`;
        stops.push(`transparent ${start}deg ${from}deg`);
        for (let d = from; d < to; d += 12) stops.push(`${shade(hue(d / 360))} ${d}deg`);
        stops.push(`${shade(hue(to / 360))} ${to}deg`, `transparent ${to}deg ${end}deg`);
      });
      paint.style.background = stops.length ? `conic-gradient(${stops.join(", ")})` : "var(--fill)";
    };
    // two services can offer a model of the same name: then each says which it is
    const names = ranked.map(([m]) => modelLabel(m) || "Unknown model");
    const lines = [];
    ranked.forEach(([name, m], i) => {
      const shown = modelLabel(name) || tr("Unknown model", "未知模型");
      const twin = names.filter((n) => n === shown).length > 1;
      const share = cost > 0 && m.cost > 0 ? Math.max(1, Math.round(m.cost / cost * 100)) : 0;
      const line = el("div", "usage-model"), what = el("div", "what"), dot = el("span", "dot");
      dot.style.background = spans[i] ? hue((spans[i][0] + spans[i][1]) / 2) : "var(--fill-strong)";
      what.append(el("b", "", shown), el("span", "", [twin ? name : "",
        tr(`${m.count} conversation${m.count === 1 ? "" : "s"}`, `${m.count} 个会话`)].filter(Boolean).join(" · ")));
      line.append(dot, what, el("span", "share", share ? `${share}%` : ""),
        el("span", "amount", m.cost > 0 || m.priced ? fmtMoney(m.cost) : tr("No price", "无价格")));
      line.title = name || "";
      line.addEventListener("mouseenter", () => pick(i));
      legend.append(line);
      lines.push([line, share, shown]);
    });
    let picked = null;
    const pick = (k) => {
      if (k === picked) return;
      picked = k;
      box.classList.toggle("reading", k !== null);
      lines.forEach(([line], i) => line.classList.toggle("on", i === k));
      draw(k);
      if (k === null || !lines[k][1]) whole(); else centre(`${lines[k][1]}%`, lines[k][2]);
    };
    // the ring is one painted circle: which stretch the pointer is on is read from its angle
    figure.addEventListener("mousemove", (event) => {
      const r = figure.getBoundingClientRect(), x = event.clientX - r.left - r.width / 2;
      const y = event.clientY - r.top - r.height / 2, far = Math.hypot(x, y) / (r.width / 2);
      const t = ((Math.atan2(x, -y) / (2 * Math.PI)) + 1) % 1;
      const k = far > 0.72 && far <= 1 ? spans.findIndex((span) => span && t >= span[0] && t < span[1]) : -1;
      pick(k < 0 ? null : k);
    });
    box.addEventListener("mouseleave", () => pick(null));
    draw(null);
    whole();
    figure.append(paint, middle);
    box.append(figure, legend);
    return box;
  }

  let data = await request("usage");
  if (!active(body)) return;
  let period = "week";
  const billing = data.billing || {};
  let currency = billing.currency || (document.documentElement.lang === "zh-CN" ? "CNY" : "USD");
  let rate = Number(billing.usd_cny_rate) || 7.25;
  const fmtMoney = (usd) => {
    if (currency === "CNY") return cnyMoney(usd * rate);
    if (currency === "BOTH") return `${cnyMoney(usd * rate)} (${money(usd)})`;
    return money(usd);
  };
  // The page is about one service at a time: what a plan covered is not money spent with a key. It opens on the
  // service of the conversation in view (or the one a new conversation would use).
  // Rows that do not say their service (a server from before they did) are all shown: none can be told apart.
  const known = data.items.some((s) => s.service);
  const current = known ? (view.state || view.overview || {}).service || "" : "";
  const services = [...new Set([current, ...data.items.map((s) => s.service)].filter(Boolean))];
  let service = current, limitItems = [];
  const mine = (s) => !service || s.service === service;
  const onPlan = () => Boolean(service) && data.items.some((s) => s.service === service && s.plan);
  const PERIODS = [["week", tr("7 days", "7 天")], ["month", tr("This month", "本月")],
    ["year", tr("This year", "本年")]];
  const periods = seg(PERIODS, period, (v) => { period = v; draw(); });
  periods.setAttribute("role", "group");
  periods.setAttribute("aria-label", tr("Period", "时间范围"));
  const tokens = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M`
    : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);
  const since = (p, back = 0) => {
    const d = new Date();
    if (p === "year") d.setFullYear(d.getFullYear() - back, 0, 1);
    else if (p === "month") d.setMonth(d.getMonth() - back, 1);
    else d.setDate(d.getDate() - 7 * (back + 1));
    d.setHours(0, 0, 0, 0);
    return d.getTime() / 1000;
  };
  const result = el("div", "usage-result"), draw = () => {
    periods.querySelectorAll("button").forEach((b, i) => b.classList.toggle("on", PERIODS[i][0] === period));
    const from = since(period);
    const found = data.items.filter((s) => s.updated >= from && mine(s));
    const cost = found.reduce((n, s) => n + (s.cost || 0), 0);
    // the same stretch of the period before, so "up 30%" compares like with like
    let change = null;
    {
      const start = since(period, 1), stop = period === "week" ? from : start + (Date.now() / 1000 - from);
      const earlier = data.items.filter((s) => s.updated >= start && s.updated < stop && mine(s))
        .reduce((n, s) => n + (s.cost || 0), 0);
      if (earlier > 0) change = cost / earlier - 1;
    }

    const overview = el("div", "usage-overview"), head = el("div", "usage-head"), total = el("div", "usage-total");
    const whole = fmtMoney(cost), cents = /^[\$¥][\d,]+\.\d\d$/.test(whole) ? whole.slice(-3) : "";
    const figure = el("b", "", cents ? whole.slice(0, -3) : whole);
    if (cents) figure.append(el("small", "", cents));
    const caption = onPlan() ? { month: tr("Covered by your plan this month, at API prices",
      "本月由订阅承担（按 API 价格折算）"), week: tr("Covered by your plan in the last 7 days, at API prices",
      "最近 7 天由订阅承担（按 API 价格折算）"), year: tr("Covered by your plan this year, at API prices",
      "今年由订阅承担（按 API 价格折算）") }[period]
      : { month: tr("Spent this month", "本月花费"), week: tr("Spent in the last 7 days",
        "最近 7 天花费"), year: tr("Spent this year", "今年花费") }[period];
    total.append(el("span", "label", caption), figure);
    if (currency === "CNY") {
      total.append(el("span", "usage-subcost", tr(`≈ ${money(cost)} USD (rate ${rate})`,
        `约合 ${money(cost)} 美元（汇率 ${rate}）`)));
    } else if (currency === "USD" && cost > 0) {
      total.append(el("span", "usage-subcost", tr(`≈ ${cnyMoney(cost * rate)} CNY`,
        `约合 ${cnyMoney(cost * rate)} 人民币`)));
    }
    if (change !== null) {
      const was = { month: tr("the same days last month", "上月同期"), week: tr("the 7 days before",
        "前 7 天"), year: tr("the same days last year", "去年同期") }[period];
      const pct = `${Math.abs(Math.round(change * 100))}%`;
      total.append(el("span", "change", change >= 0
        ? tr(`↑ ${pct} on ${was}`, `较${was}上升 ${pct}`) : tr(`↓ ${pct} on ${was}`, `较${was}下降 ${pct}`)));
    }
    head.append(total, periods);
    overview.append(head);
    // nothing spent in the period: a sentence that says so, not an empty chart that looks broken
    overview.append(cost > 0 ? usageChart(found, period, fmtMoney)
      : el("div", "usage-empty", onPlan() ? tr("Nothing used on this plan in this period.",
        "这段时间没有使用该订阅。") : tr("Nothing spent in this period.", "这段时间没有花费。")));
    const totalIn = found.reduce((n, s) => n + (s.input || 0), 0);
    const totalCached = found.reduce((n, s) => n + (s.cached || 0), 0);
    const totalOut = found.reduce((n, s) => n + (s.output || 0), 0);
    const totalCalls = found.reduce((n, s) => n + (s.model_calls || s.calls || 0), 0);
    const cacheRate = totalIn > 0 ? `${Math.round(totalCached / totalIn * 100)}%` : "—";
    const figures = el("div", "usage-figures");
    const stat = (label, n) => { const box = el("div", "usage-stat");
      box.append(el("span", "", label), el("b", "", n)); return box; };
    figures.append(
      stat(tr("Conversations", "会话数"), found.length.toLocaleString()),
      stat(tr("Per conversation", "单会话均价"), found.length ? fmtMoney(cost / found.length) : "—"),
      stat(tr("Input tokens", "输入 Tokens"), tokens(totalIn)),
      stat(tr("Output tokens", "输出 Tokens"), tokens(totalOut)),
      stat(tr("Cached tokens", "缓存命中"), `${tokens(totalCached)} (${cacheRate})`),
      stat(tr("Total tokens", "总计 Tokens"), tokens(totalIn + totalOut)),
      stat(tr("Requests", "请求次数"), totalCalls.toLocaleString()),
      stat(tr("Est. RMB", "人民币估算"), cnyMoney(cost * rate)),
    );
    overview.append(figures);
    result.replaceChildren(overview);

    const models = new Map();
    for (const s of found) {
      const m = models.get(s.model) || { cost: 0, priced: false, count: 0, input: 0, cached: 0, output: 0, calls: 0 };
      m.cost += s.cost || 0; m.count += 1; m.priced = m.priced || s.cost_known !== false;
      m.input += s.input || 0; m.cached += s.cached || 0; m.output += s.output || 0;
      m.calls += s.model_calls || s.calls || 0;
      models.set(s.model, m);
    }
    if (!models.size) return;
    result.append(el("h3", "", tr("By model", "按模型统计")), modelRing(models, cost, fmtMoney));
    // Per-model detailed token & CNY breakdown table
    const table = el("table", "usage-table");
    const thead = el("thead");
    const hr = el("tr");
    for (const col of [tr("Model", "模型"), tr("Calls", "调用"), tr("Input", "输入"), tr("Cached", "缓存"),
      tr("Output", "输出"), tr("USD", "美元"), tr("CNY (¥)", "人民币")]) {
      hr.append(el("th", "", col));
    }
    thead.append(hr);
    const tbody = el("tbody");
    for (const [name, m] of [...models].sort((a, b) => (b[1].cost - a[1].cost) || (b[1].input - a[1].input))) {
      const trEl = el("tr");
      trEl.append(
        el("td", "raw", modelLabel(name) || tr("Unknown", "未知")),
        el("td", "", String(m.calls)),
        el("td", "", tokens(m.input)),
        el("td", "", tokens(m.cached)),
        el("td", "", tokens(m.output)),
        el("td", "", m.priced ? money(m.cost) : "—"),
        el("td", "", m.priced ? cnyMoney(m.cost * rate) : tr("Unpriced", "未定价")),
      );
      tbody.append(trEl);
    }
    table.append(thead, tbody);
    const tableWrap = el("div", "usage-table-wrap");
    tableWrap.append(table);
    result.append(tableWrap);
    if (found.some((s) => s.cost_known === false)) {
      result.append(text(tr("Some models have no known price, so the totals leave them out. "
        + "You can add custom pricing below.",
        "部分模型没有已知价格，总计未包含它们。可在下方为任意模型配置自定义单价。")));
    }
  };
  // asked apart from the totals: a service may take seconds to answer, and the page should not wait for it
  const limitsBox = el("div", "usage-limits-slot");
  const drawLimits = () => {
    const shown = limitItems.filter((item) => !service || item.service === service);
    limitsBox.replaceChildren(...(shown.length ? [el("h3", "", tr("Plan limits", "订阅额度")),
      planLimits(shown, () => loadLimits(true))] : []));
  };
  const loadLimits = async (fresh) => {
    const found = await request("limits", fresh ? { fresh: 1 } : {}).catch(() => ({ items: [] }));
    if (!active(body)) return;
    limitItems = found.items;
    drawLimits();
  };
  loadLimits(false);
  const filter = el("label", "usage-filter");
  filter.append(el("span", "", tr("Service", "服务")), select([["", tr("All services", "全部服务")],
    ...services.map((name) => [name, name])], service, (value) => { service = value; drawLimits(); draw(); }));
  filter.hidden = !services.length;

  // Billing toolbar: currency toggle (CNY / USD / Both), editable USD->CNY rate, and CSV export.
  const billingBar = el("div", "usage-billing-bar");
  const curSel = select([
    ["CNY", tr("CNY (¥)", "人民币 (¥)")],
    ["USD", tr("USD ($)", "美元 ($)")],
    ["BOTH", tr("CNY + USD", "双币 (¥/$)")],
  ], currency, async (value) => {
    currency = value;
    draw();
    if (data.billing) {
      await post("usage-settings", { currency: value }).catch(() => {});
    }
  });
  curSel.setAttribute("aria-label", tr("Currency", "计费币种"));
  const rateBox = textBox(String(rate), "number", "7.25");
  rateBox.step = "0.01"; rateBox.min = "0.1"; rateBox.max = "100"; rateBox.className = "usage-rate-input";
  rateBox.setAttribute("aria-label", tr("USD to CNY rate", "美元兑人民币汇率"));
  const saveRate = button(tr("Save rate", "保存汇率"), async () => {
    const val = Number(rateBox.value);
    if (!Number.isFinite(val) || val < 0.1 || val > 100) {
      throw new Error(tr("Enter a valid rate (0.1–100).", "请输入有效汇率（0.1–100）。"));
    }
    rate = val;
    if (data.billing) {
      await post("usage-settings", { usd_cny_rate: rate });
      data = await request("usage");
    }
    draw();
    toast(tr(`Exchange rate saved: 1 USD = ${rate} CNY`, `汇率已保存：1 USD = ${rate} CNY`));
  });
  const exportCsv = button(tr("Export CSV", "导出账单 CSV"), () => {
    const from = since(period);
    const found = data.items.filter((s) => s.updated >= from && mine(s));
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const header = ["session_id", "title", "model", "service", "calls", "input_tokens", "cached_tokens",
      "output_tokens", "total_tokens", "cost_usd", "cost_cny", "updated"];
    const lines = [header.join(",")];
    for (const s of found) {
      const usd = Number(s.cost || 0);
      lines.push([
        s.id, s.title || "", s.model || "", s.service || "", s.model_calls || s.calls || 0,
        s.input || 0, s.cached || 0, s.output || 0, (s.input || 0) + (s.output || 0),
        usd.toFixed(6), (usd * rate).toFixed(4), new Date((s.updated || 0) * 1000).toISOString(),
      ].map(esc).join(","));
    }
    const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `freehand-usage-${period}-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(tr("Usage CSV exported", "用量账单 CSV 已导出"));
  });
  billingBar.append(
    el("span", "usage-bar-label", tr("Currency", "币种")), curSel,
    el("span", "usage-bar-label", tr("1 USD =", "1 美元 =")), rateBox, el("span", "usage-bar-label", "CNY"),
    saveRate, exportCsv,
  );

  // Custom model price editor (for unpriced domestic/private gateway models)
  const customWrap = el("div", "settings-block");
  const priceModel = textBox("", "text", "deepseek-v3 / qwen-max");
  const priceCur = select([["CNY", "CNY (¥ / 1M)"], ["USD", "USD ($ / 1M)"]], "CNY");
  const priceIn = textBox("", "number", "2.0"); priceIn.step = "0.01";
  const priceOut = textBox("", "number", "8.0"); priceOut.step = "0.01";
  const savePrice = button(tr("Save price", "保存单价"), async () => {
    const m = priceModel.value.trim();
    if (!m) throw new Error(tr("Enter a model ID.", "请填写模型 ID。"));
    await post("usage-settings", {
      model: m, price_currency: priceCur.value,
      input_per_m: Number(priceIn.value || 0), output_per_m: Number(priceOut.value || 0),
    });
    data = await request("usage");
    if (active(body)) { draw(); toast(tr("Custom model price saved", "模型自定义单价已保存")); }
  }, "ink");
  customWrap.append(
    card(tr("Model ID", "模型 ID"), tr("Exact model ID or base name.", "输入完整模型 ID 或基础名称。"), priceModel),
    card(tr("Unit", "计价单位"), "", priceCur),
    card(tr("Input / 1M tokens", "输入单价 / 百万 Tokens"), "", priceIn),
    card(tr("Output / 1M tokens", "输出单价 / 百万 Tokens"), "", priceOut),
    actions("", savePrice),
  );
  const customDisclosure = disclosure(tr("Custom model pricing (¥ / $ per 1M tokens)",
    "自定义模型单价（每百万 Tokens）"), customWrap);

  body.replaceChildren(filter, billingBar, limitsBox, result, customDisclosure,
    text(data.note, "lede fine-print"),
    text(tr("A conversation counts in the period it was last used in, whole; this is not an invoice. Not every "
      + "service reports its quota, and none is made up here.", "会话按最后使用时间整体计入；这不是账单。并非所有服务"
      + "都会报告额度，这里不会编造。"), "lede fine-print"));
  draw();
}
