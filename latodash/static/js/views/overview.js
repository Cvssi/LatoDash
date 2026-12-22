// Overview: KPIs, live inference, health, hardware, token throughput, recent activity.
import { api } from "../api.js";
import { store } from "../store.js";
import { h, icon, pill, toast, confirmDialog } from "../ui.js";
import { TimeChart, BarChart, gauge, tone, css } from "../charts.js";
import * as f from "../fmt.js";

const CHECK = "M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z";

function card(title, body, { sub, actions, cls = "" } = {}) {
  return h("div", { class: `card ${cls}` },
    h("div", { class: "card-head" },
      h("div", { class: "card-title" }, h("span", { class: "dot" }), title),
      sub ? h("div", { class: "card-sub" }, sub) : null, actions || null),
    body);
}

// ---- her self-alerts (LatoChan 2.15): what she'd DM the owner about, and the server check behind it.
// Read-only: GET /api/bot-alerts reads /run/lato-health/health.json + her alerts state over SSH every minute.
const LEVEL_TONE = { critical: "crit", warning: "warn" };
const SERVICE_NAMES = { ollama: "Ollama", homeassistant: "Home Assistant", searxng: "SearXNG" };

function alertRows(d) {
  const now = Date.now() / 1000;
  const rows = [];
  if (d.waiting && !d.waiting.answered) {
    rows.push(h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr" } },
      pill((d.waiting.test ? "test · " : "") + (d.waiting.escalated ? "friend asked" : "waiting for you"),
        d.waiting.test ? "info" : d.waiting.escalated ? "crit" : "warn"),
      h("span", { class: "small" }, d.waiting.escalated
        ? `You didn't answer her DM from ${f.hm(d.waiting.since)}, so she asked ${d.waiting.friend || "a trusted friend"} to get hold of you.`
        : `She DM'd you at ${f.hm(d.waiting.since)}. A reply or a reaction there stops her asking a friend.`)));
  }
  for (const a of d.open || []) {
    const state = a.told ? `told you ${f.ago(a.since, now)}` : a.held ? "waits for the morning (quiet hours)" : "checking again…";
    rows.push(h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr auto" } },
      pill(a.level || "?", LEVEL_TONE[a.level] || ""),
      h("span", { class: "ellipsis small", title: a.key }, a.what || a.key),
      h("span", { class: "muted small" }, state)));
  }
  for (const a of d.later || []) {
    rows.push(h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr" } },
      pill("morning", "info"), h("span", { class: "ellipsis small" }, a.what || a.key)));
  }
  if (!rows.length) rows.push(h("div", { class: "empty" }, "Nothing wrong: she has nothing to tell you 🎉"));
  return rows;
}

// ---- what she watched on your streams (LatoChan 2.26): GET /api/watched = `lato-watched --json`
const dayOf = (t) => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function watchedRows(d) {
  const rows = (d.shows || []).map((s) => h("details", {},
    h("summary", {}, h("strong", {}, s.name), h("span", { class: "muted small" },
      ` · ${[s.sittings[0].what, s.episodes ? `of ${s.episodes}` : "", dayOf(s.last)].filter(Boolean).join(" · ")}`)),
    ...s.sittings.map((e) => h("div", { class: "section-gap" },
      h("div", { class: "small" }, [e.what || "watched", dayOf(e.ended), `${e.minutes} min${e.seen ? "" : ", not to the end"}`, e.with.length ? `with ${e.with.join(", ")}` : ""].filter(Boolean).join(" · ")),
      h("div", { class: "muted small" }, e.recap || "no summary"))),
    s.characters.length ? h("div", { class: "section-gap small" }, ...s.characters.map(([name, note]) => h("div", {}, h("strong", {}, name), ` ${note}`))) : null));
  for (const g of d.games || []) {
    rows.push(h("div", { class: "row small" }, h("strong", {}, g.name), h("span", { class: "muted" },
      `streamed by ${g.who} · ${g.times}× · ${playFor(g.secs)} · ${dayOf(g.last)}`)));
  }
  return rows.length ? rows : [h("div", { class: "empty" }, "Nothing yet. She starts a list the first time you stream an episode.")];
}

// ---- play time (LatoChan 2.16): GET /api/playtime = `lato-playtime --json`, her own records of friends' games
const SPANS = [["today", "Today"], ["week", "7 days"], ["month", "30 days"]];

const playFor = (s) => (s < 60 ? "0m" : s < 3600 ? `${Math.floor(s / 60)}m` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`);

function playRows(d, span, onOptout) {
  const people = (d.people || []).filter((p) => p.optout || p.month.secs || p.playing.length)
    .sort((a, b) => b[span].secs - a[span].secs);
  if (!people.length) return [h("div", { class: "empty" }, "No play time recorded yet.")];
  const most = Math.max(1, ...people.map((p) => p[span].secs));
  return people.map((p) => {
    const games = p[span].games;
    const what = p.optout ? "opted out: nothing is recorded"
      : games.length ? games.slice(0, 4).map((g) => `${g.game} ${playFor(g.secs)}`).join(" · ") : "nothing";
    const sw = h("input", { type: "checkbox", checked: !p.optout, "aria-label": `Record ${p.name}'s games` });
    sw.addEventListener("change", () => onOptout(p, !sw.checked, sw));
    return h("div", { class: "list-row", style: { gridTemplateColumns: "110px 1fr 70px 110px auto" } },
      h("span", { class: "ellipsis" }, p.name),
      h("div", {}, h("div", { class: "ellipsis small muted", title: what }, what),
        h("div", { class: "bar-line" }, h("i", { style: { width: `${100 * p[span].secs / most}%` } }))),
      h("span", { class: "num small" }, p[span].secs ? playFor(p[span].secs) : "—"),
      p.playing.length ? pill(p.playing[0], "ok") : h("span", { class: "muted small" }, p.last ? `last ${f.ago(p.last, d.now)}` : ""),
      h("label", { class: "switch", title: "Record what they play. Off = she stops and deletes their history." }, sw, h("span", { class: "track" })));
  });
}

// ---- inside her (LatoChan 2.18): GET /api/state = `lato-state json`: what's scheduled, her mood, the votes on her messages
const JOB_KIND = { say: "message", dm: "DM", light: "light", followup: "follow-up", rule: "rule" };

function jobRows(d, onCancel) {
  if (!d.jobs.length) return [h("div", { class: "empty" }, "Nothing scheduled.")];
  return d.jobs.map((j) => h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr auto" } },
    pill(JOB_KIND[j.kind] || j.kind, j.kind === "rule" ? "info" : ""),
    h("div", {}, h("div", { class: "ellipsis small", title: j.what }, j.what), h("div", { class: "muted small" }, `${j.label} · asked by ${j.who}`)),
    j.cancelling ? h("span", { class: "muted small" }, "cancelling…")
      : h("button", { class: "btn sm ghost", onclick: (e) => onCancel(j, e.currentTarget) }, "Cancel")));
}

function moodRows(m) {
  if (!m) return [h("div", { class: "empty" }, "No mood yet (the Mood module is off).")];
  const bar = (name, value, max, text) => h("div", { class: "list-row", style: { gridTemplateColumns: "90px 1fr 60px" } },
    h("span", { class: "ellipsis small" }, name),
    h("div", { class: "bar-line" }, h("i", { style: { width: `${Math.min(100, 100 * Math.abs(value) / max)}%` } })),
    h("span", { class: "num small" }, text));
  return [bar("Energy", m.energy, 10, `${Math.round(m.energy)}/10`), bar("Annoyance", m.annoyance, 10, `${m.annoyance}/10`),
    ...m.fondness.filter((x) => Math.abs(x.value) >= 0.3).map((x) => bar(x.value < 0 ? `dislikes ${x.name}` : `likes ${x.name}`, x.value, 5,
      `${x.value > 0 ? "+" : ""}${x.value}`))];
}

function feedbackRows(fb) {
  if (!fb) return [h("div", { class: "empty" }, "Off. Settings → Modules → Feedback.")];
  if (!fb.latest.length) return [h("div", { class: "empty" }, "No votes yet: react with 👍 or 👎 to one of her messages.")];
  return fb.latest.slice(0, 8).map((x) => h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr" } },
    h("span", {}, x.score > 0 ? "👍" : "👎"),
    h("div", {}, h("div", { class: "muted small ellipsis", title: x.asked }, x.who ? `${x.who}: ${x.asked}` : "her own line"),
      h("div", { class: "small", title: `by ${x.by} · v${x.version}${x.think ? " · thought about it" : ""}` }, x.said))));
}

const waitFor = (s) => (s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);

function checkRows(d) {
  const c = d.check || {}, s = d.server;
  if (!c.installed) {
    return [h("div", { class: "empty" }, "No report from the server check. Install it on the server: sudo bash ~/latochan-stage/deploy/install-health.sh")];
  }
  const cell = (k, v, cls = "") => h("div", { class: "stat" }, h("div", { class: "k" }, k), h("div", { class: `v ${cls}` }, v));
  const gpus = (s.gpus || []).map((g) => cell(`GPU ${g.index}`,
    `${f.temp(g.temp)} · ${g.power ?? "—"}/${g.limit ?? "?"} W · ${f.pct(g.util)}`, g.temp >= 85 ? "crit" : g.temp >= 80 ? "warn" : ""));
  const missing = s.gpus_expected && (s.gpus || []).length < s.gpus_expected;
  const disk = Object.entries(s.disk || {}).map(([path, x]) => cell(`Disk ${path}`, `${f.pct(x.used_pct)} used · ${x.free_gb} GB free`,
    x.used_pct >= 90 ? "crit" : x.used_pct >= 80 ? "warn" : ""));
  const mem = s.memory || {};
  const boot = s.last_boot;
  const lag = d.lag, model = s.model;
  return [
    h("div", { class: "stats" },
      cell("Driver", s.driver ? `${s.driver} · ${s.kernel}` : `NOT loaded · ${s.kernel}`, s.driver ? "" : "crit"),
      cell("GPUs", `${(s.gpus || []).length} of ${s.gpus_expected ?? "?"}`, missing ? "crit" : ""),
      ...gpus, ...disk,
      cell("RAM free", mem.avail_pct == null ? "—" : `${f.pct(mem.avail_pct)} · ${mem.avail_gb} GB`, mem.avail_pct < 5 ? "crit" : ""),
      lag ? cell("Reply time · 1 h", lag.replies ? `${waitFor(lag.typical)} · slowest ${waitFor(lag.slowest)}` : "no replies",
        lag.slowest > 180 ? "crit" : lag.slowest > 60 ? "warn" : "") : null,
      model && model.reloads != null ? cell("Model reloads · 10 min", `${model.reloads}`, model.reloads >= 3 ? "crit" : "") : null,
      cell("Last shutdown", !boot ? "—" : boot.clean === false ? `NOT clean · back ${f.dayTime(boot.started_again)}` : "clean",
        boot && boot.clean === false ? "warn" : "")),
    h("div", { class: "row section-gap" },
      Object.entries(s.services || {}).map(([k, up]) => pill(`${SERVICE_NAMES[k] || k} ${up ? "answers" : "DOWN"}`, up ? "ok" : "crit")),
      (s.failed_units || []).map((u) => pill(`failed: ${u}`, "crit")),
      s.xid ? pill(`${s.xid} GPU error line${s.xid === 1 ? "" : "s"} in the kernel log`, "crit") : null,
      s.gpu_error ? h("span", { class: "muted small", title: s.gpu_error }, s.gpu_error) : null),
  ];
}

function kpi(label, cls = "") {
  const value = h("div", { class: `kpi-value ${cls}` }, "—");
  const foot = h("div", { class: "kpi-foot" }, " ");
  const el = h("div", { class: "card kpi" }, h("div", { class: "kpi-label" }, label), value, foot);
  return {
    el,
    set(v, unit, footText, t) {
      value.replaceChildren(v ?? "—", unit ? h("small", {}, unit) : "");
      foot.textContent = footText || " ";
      foot.title = footText || "";
      if (t) el.dataset.tone = t; else delete el.dataset.tone;
    },
  };
}

function stat(k) {
  const v = h("div", { class: "v" }, "—");
  return { el: h("div", { class: "stat" }, h("div", { class: "k" }, k), v), v };
}

// One compact panel per GPU, used when the server has several cards (two RTX 3080s; Ollama
// splits her model across both, so no card is "the" inference card).
function gpuPanel(x, i) {
  const temp = x.temp_junction ?? x.temp_edge;
  const vp = x.vram_total && x.vram_used != null ? (100 * x.vram_used) / x.vram_total : null;
  const cell = (k, v, cls = "") => h("div", { class: "stat" }, h("div", { class: "k" }, k), h("div", { class: `v ${cls}` }, v));
  const hot = x.temp_junction != null ? x.temp_junction >= 100 ? "crit" : x.temp_junction >= 95 ? "warn" : "" : temp >= 92 ? "crit" : temp >= 85 ? "warn" : "";
  const fan = x.fan_rpm != null ? `${f.num(x.fan_rpm)} rpm` : x.fan_pct != null ? `${x.fan_pct}%` : "—";
  return h("div", { class: "gpu-panel", dataset: { primary: i === 0 ? "1" : "0" } },
    h("div", { class: "row" }, h("b", {}, (x.name || "GPU").replace("NVIDIA GeForce ", "").replace("Radeon RX ", "")),
      h("span", { class: "spacer" }), h("span", { class: "muted small" }, `GPU ${x.index ?? i}`)),
    h("div", { class: "gpu-big" }, h("span", { class: "num" }, f.pct(x.busy)), h("small", {}, "busy")),
    h("div", { class: "stats gpu-stats" },
      cell("Temp", x.temp_junction != null ? `${f.temp(temp)} · edge ${f.temp(x.temp_edge)}` : f.temp(temp), hot),
      cell("Power", x.power_w == null ? "—" : `${x.power_w} / ${x.power_cap_w ?? "?"} W`),
      cell("Fan", fan),
      cell("Clocks", `${x.sclk_mhz ?? "—"} / ${x.mclk_mhz ?? "—"} MHz`)),
    h("div", { class: "row small muted" }, "VRAM", h("span", { class: "spacer" }),
      h("span", { class: "num small" }, x.vram_total ? `${f.bytes(x.vram_used)} / ${f.bytes(x.vram_total, 0)} · ${f.pct(vp)}` : "—")),
    // style as an object: h() sets el.style.x from JS. A style="" attribute string is blocked by the CSP.
    h("div", { class: "bar-line" }, h("i", { style: { width: `${vp ?? 0}%`, background: vp > 98.5 ? css("--crit") : "" } })));
}

export function mount(root) {
  // ---- KPI row
  const k = {
    bot: kpi("LatoChan"), model: kpi("Model", "kpi-sm"), speed: kpi("Gen speed"),
    tokens: kpi("Tokens · 24h"), replies: kpi("Replies · 24h"), health: kpi("Health"),
  };

  // ---- live inference
  const inferTitle = h("div", { class: "infer-title" }, "Idle");
  const inferSub = h("div", { class: "muted small" }, "waiting for messages");
  const prog = h("div", { class: "progress" }, h("i"));
  const ctxBar = h("div", { class: "bar-line" }, h("i"));
  const ctxText = h("span", { class: "num small" }, "—");
  const lastIn = h("div", { class: "last-msg" }, h("span", { class: "muted" }, "No messages yet"));
  const lastGen = h("div", { class: "stats" });
  const infer = h("div", { class: "infer", dataset: { phase: "idle" } },
    h("div", { class: "infer-state" }, h("div", { class: "infer-icon" }, h("i")), h("div", {}, inferTitle, inferSub)),
    prog,
    h("div", {}, h("div", { class: "row small muted" }, "Context window", h("span", { class: "spacer" }), ctxText), ctxBar),
    lastIn, lastGen);

  const alertsBox = h("div", { class: "alerts" });

  // ---- her self-alerts + the server check
  const botAlertsList = h("div", { class: "list" }, h("div", { class: "empty" }, "Loading…"));
  const checkBox = h("div", {}, h("div", { class: "empty" }, "Loading…"));
  const botAlertsState = h("span", {});
  const checkState = h("span", {});
  const botAlertsCard = card("Her alerts", botAlertsList, {
    sub: "what she DMs you about when something's wrong",
    actions: h("div", { class: "row" }, botAlertsState, h("a", { class: "btn sm ghost", href: "#settings" }, "Settings →")) });
  const checkCard = card("Server check", checkBox, { sub: "lato-health · every minute", actions: checkState });

  // ---- schedule, mood, feedback
  const loading = () => h("div", { class: "list" }, h("div", { class: "empty" }, "Loading…"));
  const jobBox = loading(), moodBox = loading(), voteBox = loading(), voteSum = h("span", { class: "muted small num" });
  async function cancelJob(j, btn) {
    if (!await confirmDialog({ title: `Cancel #${j.id}?`, body: `${j.what} (${j.label}, asked by ${j.who})`, confirm: "Cancel it", danger: true })) return;
    btn.disabled = true;
    try { await api.post("/api/state/cancel", { id: j.id }); toast(`#${j.id} will be cancelled`, "she picks it up within 15 seconds"); } catch (e) {
      toast("Couldn't cancel that", e.message || String(e), "error");
    }
    refreshState();
  }
  async function refreshState() {
    if (document.hidden) return;
    let d;
    try { d = await api.get("/api/state"); } catch (e) {
      [jobBox, moodBox, voteBox].forEach((b) => b.replaceChildren(h("div", { class: "empty" }, `Couldn't read it (needs LatoChan 2.18): ${e.message || e}`)));
      return;
    }
    jobBox.replaceChildren(...jobRows(d, cancelJob));
    moodBox.replaceChildren(...moodRows(d.mood));
    voteBox.replaceChildren(...feedbackRows(d.feedback));
    voteSum.textContent = d.feedback ? `${d.feedback.up} 👍 · ${d.feedback.down} 👎 · ${d.feedback.days} days` : "";
  }

  // ---- play time
  const playBox = h("div", { class: "list" }, h("div", { class: "empty" }, "Loading…"));
  let playSpan = "week", playData = null;
  const spanBtns = SPANS.map(([key, text]) => h("button", { class: "chip", "aria-pressed": String(key === playSpan), onclick: () => {
    playSpan = key;
    spanBtns.forEach((b, i) => b.setAttribute("aria-pressed", String(SPANS[i][0] === key)));
    drawPlay();
  } }, text));
  const playCard = card("Play time", playBox, { sub: "what friends play, from her own records · only friends, never strangers",
    actions: h("div", { class: "row" }, spanBtns) });
  async function setOptout(p, out, input) {
    if (out && !await confirmDialog({ title: `Stop recording ${p.name}?`, danger: true, confirm: "Stop and delete",
      body: "Their play history is deleted within a minute. That can't be undone (backups keep it for two weeks)." })) { input.checked = true; return; }
    try {
      await api.post("/api/playtime", { id: p.id, optout: out });
      toast(out ? `${p.name} isn't recorded any more` : `Recording ${p.name}'s games again`);
      p.optout = out;
    } catch (e) { toast("Couldn't change that", e.message || String(e), "error"); input.checked = !input.checked; }
    drawPlay();
  }
  function drawPlay() { if (playData) playBox.replaceChildren(...playRows(playData, playSpan, setOptout)); }
  async function refreshPlay() {
    if (document.hidden) return;
    try { playData = await api.get("/api/playtime"); drawPlay(); } catch (e) {
      if (!playData) playBox.replaceChildren(h("div", { class: "empty" }, `Couldn't read play time (needs LatoChan 2.16): ${e.message || e}`));
    }
  }

  // ---- what she watched
  const watchedBox = h("div", { class: "list" }, h("div", { class: "empty" }, "Loading…"));
  const watchedCard = card("Watched with her", watchedBox, { sub: "episodes on your streams with her own summaries, and games people streamed" });
  async function refreshWatched() {
    if (document.hidden) return;
    try { watchedBox.replaceChildren(...watchedRows(await api.get("/api/watched"))); } catch (e) {
      watchedBox.replaceChildren(h("div", { class: "empty" }, `Couldn't read it (needs LatoChan 2.26): ${e.message || e}`));
    }
  }

  // ---- hardware
  const cpuG = gauge(), gpuG = gauge(), memG = gauge();
  const cpuS = { temp: stat("Package temp"), mhz: stat("Clock"), load: stat("Load 1/5/15"), proc: stat("Ollama CPU") };
  const gpuS = { junction: stat("Hotspot"), edge: stat("Edge / Mem"), power: stat("Power"), fan: stat("Fan"),
                 clocks: stat("Core / Mem clk"), volt: stat("VDDGFX") };
  const memS = { swap: stat("Swap"), disk: stat("Disk /"), rx: stat("Net ↓"), tx: stat("Net ↑"),
                 ollama: stat("Model RSS"), bot: stat("Bot RSS") };
  const vramBar = h("div", { class: "bar-line" }, h("i"));
  const vramText = h("span", { class: "num small" }, "—");
  const gpuMulti = h("div", { class: "gpu-multi", hidden: true });   // one panel per card when several GPUs exist
  const cores = h("div", { class: "cores" });
  const cpuCanvas = h("canvas", { class: "chart" }), gpuCanvas = h("canvas", { class: "chart" }), netCanvas = h("canvas", { class: "chart" });

  const cpuCard = card("CPU", [h("div", { class: "hw" }, cpuG.el, h("div", { class: "stats" }, Object.values(cpuS).map((s) => s.el))), cores, cpuCanvas],
    { sub: "Xeon E5-2680 v4 · 14c/28t" });
  const gpuSingle = h("div", {}, h("div", { class: "hw" }, gpuG.el, h("div", { class: "stats" }, Object.values(gpuS).map((s) => s.el))),
    h("div", { class: "section-gap" }, h("div", { class: "row small muted" }, "VRAM", h("span", { class: "spacer" }), vramText), vramBar));
  const gpuCard = card("GPU", [gpuSingle, gpuMulti, gpuCanvas], { sub: "waiting for data" });
  const gpuSub = gpuCard.querySelector(".card-sub");
  const memCard = card("Memory · Disk · Network", [h("div", { class: "hw" }, memG.el, h("div", { class: "stats" }, Object.values(memS).map((s) => s.el))), netCanvas],
    { sub: "64 GB DDR4 ECC" });

  // ---- throughput charts
  const speedCanvas = h("canvas", { class: "chart tall" });
  const hourlyCanvas = h("canvas", { class: "chart tall" });
  const legend = (items) => h("div", { class: "legend" }, items.map(([c, t]) => h("span", {}, h("i", { style: { background: c } }), t)));

  // ---- lists
  const apiList = h("div", { class: "list" });
  const errList = h("div", { class: "list" });
  const svcList = h("div", { class: "list" });

  root.replaceChildren(
    h("div", { class: "grid g-kpi" }, Object.values(k).map((x) => x.el)),
    h("div", { class: "grid g-21" },
      card("Live inference", infer, { sub: "llama.cpp runner via Ollama" }),
      card("Health & alerts", alertsBox)),
    h("div", { class: "grid g-2" }, botAlertsCard, checkCard),
    h("div", { class: "grid" }, playCard, watchedCard),
    h("div", { class: "grid g-3" },
      card("Scheduled", jobBox, { sub: "reminders, rules, her follow-ups" }),
      card("Mood", moodBox, { sub: "fades back to neutral by itself" }),
      card("Feedback", voteBox, { actions: voteSum })),
    h("div", { class: "grid g-3" }, cpuCard, gpuCard, memCard),
    h("div", { class: "grid g-2" },
      card("Token speed · 24h", [legend([[css("--ok"), "generation tok/s"], [css("--accent"), "prompt tok/s"], [css("--blue"), "CLI requests"]]), speedCanvas],
        { sub: "one dot per LLM request" }),
      card("Tokens per hour · 24h", [legend([[css("--accent"), "prompt"], [css("--ok"), "generated"]]), hourlyCanvas])),
    h("div", { class: "grid g-3" },
      card("Recent API calls", apiList, { actions: h("a", { class: "btn sm ghost", href: "#api" }, "All →") }),
      card("Warnings & errors", errList, { actions: h("a", { class: "btn sm ghost", href: "#logs" }, "Logs →") }),
      card("Services", svcList)),
  );

  // ---- charts
  const accent = css("--accent"), ok = css("--ok"), cyan = css("--cyan"), magenta = css("--magenta"), blue = css("--blue"), warn = css("--warn");
  const cpuChart = new TimeChart(cpuCanvas, {
    window: 300, yMax: 100, axisFmt: (v) => `${v}%`,
    series: [{ label: "CPU", color: accent, fill: true, value: (p) => p.cpu?.pct, fmt: (v) => f.pct(v, 1) },
             { label: "Temp", color: warn, value: (p) => p.cpu?.temp, fmt: f.temp, width: 1.2 }],
  });
  // With several cards (her model is split over both 3080s): busiest card, hottest card, total power.
  const cards = (p) => (p.gpu?.gpus?.length ? p.gpu.gpus : p.gpu ? [p.gpu] : []);
  const vals = (p, get) => cards(p).map(get).filter((v) => v != null);
  const most = (p, get) => { const v = vals(p, get); return v.length ? Math.max(...v) : null; };
  const total = (p, get) => { const v = vals(p, get); return v.length ? Math.round(v.reduce((a, b) => a + b, 0) * 10) / 10 : null; };
  const gpuChart = new TimeChart(gpuCanvas, {
    window: 300, yMax: 110, axisFmt: (v) => `${v}`,
    series: [{ label: "Busy (max)", color: accent, fill: true, value: (p) => most(p, (g) => g.busy), fmt: (v) => f.pct(v) },
             { label: "Temp (hottest)", color: warn, value: (p) => most(p, (g) => g.temp_junction ?? g.temp_edge), fmt: f.temp, width: 1.2 },
             { label: "Power (all)", color: cyan, value: (p) => total(p, (g) => g.power_w), fmt: (v) => (v == null ? "—" : `${v} W`), width: 1.2 }],
  });
  const netChart = new TimeChart(netCanvas, {
    window: 300, axisFmt: (v) => f.bytes(v, 0).replace(" ", ""),
    series: [{ label: "↓ rx", color: cyan, fill: true, value: (p) => p.net?.rx_bps, fmt: f.rate },
             { label: "↑ tx", color: magenta, value: (p) => p.net?.tx_bps, fmt: f.rate }],
  });
  const speedChart = new TimeChart(speedCanvas, {
    window: 86400, dots: true, lines: 4, now: () => store.serverNow(), axisFmt: (v) => `${Math.round(v)}`,
    timeFmt: (t) => f.dayTime(t),
    series: [{ label: "gen", color: ok, value: (g) => (g.source === "cli" ? null : g.gen_tps), fmt: (v) => (v == null ? "—" : `${v.toFixed(1)} tok/s`), line: true },
             { label: "prompt", color: accent, value: (g) => g.prompt_tps, fmt: (v) => (v == null ? "—" : `${v.toFixed(1)} tok/s`) },
             { label: "cli gen", color: blue, value: (g) => (g.source === "cli" ? g.gen_tps : null), fmt: (v) => (v == null ? "—" : `${v.toFixed(1)} tok/s`) }],
    extraTip: (g) => [[null, `${g.prompt_tokens} in → ${g.gen_tokens} out · ${f.ms(g.total_ms)}`]],
  });
  const hourlyChart = new BarChart(hourlyCanvas, {
    axisFmt: (v) => f.compact(v), valueFmt: (v) => f.num(v),
    series: [{ label: "prompt", color: accent }, { label: "generated", color: ok }],
  });

  // ---- renderers
  function renderMetrics() {
    const m = store.metrics.at(-1);
    cpuChart.setPoints(store.metrics); gpuChart.setPoints(store.metrics); netChart.setPoints(store.metrics);
    if (!m) return;
    const c = m.cpu || {}, g = m.gpu || {}, mem = m.mem || {}, cg = m.cgroups || {};
    cpuG.set(c.pct, f.pct(c.pct), "cpu", tone(c.pct, 75, 92));
    cpuS.temp.v.textContent = f.temp(c.temp);
    cpuS.mhz.v.textContent = c.mhz ? `${f.num(c.mhz)} MHz` : "—";
    cpuS.load.v.textContent = c.load ? c.load.map((x) => x.toFixed(2)).join(" ") : "—";
    const oc = (cg["ollama.service"]?.cores ?? 0) + (cg["lato-llm.service"]?.cores ?? 0) || cg["ollama.service"]?.cores;
    cpuS.proc.v.textContent = oc == null ? "—" : `${oc.toFixed(2)} cores`;
    if (c.cores?.length) {
      if (cores.children.length !== c.cores.length) cores.replaceChildren(...c.cores.map(() => h("i", {}, h("b"))));
      c.cores.forEach((v, i) => { cores.children[i].firstChild.style.height = `${Math.min(100, v)}%`; cores.children[i].title = `core ${i}: ${f.pct(v)}`; });
    }
    gpuG.set(g.busy, f.pct(g.busy), "busy", tone(g.temp_junction, 95, 100));
    gpuS.junction.v.textContent = f.temp(g.temp_junction);
    gpuS.junction.v.className = `v ${g.temp_junction >= 100 ? "crit" : g.temp_junction >= 95 ? "warn" : ""}`;
    gpuS.edge.v.textContent = `${f.temp(g.temp_edge)} / ${f.temp(g.temp_mem)}`;
    gpuS.power.v.textContent = g.power_w == null ? "—" : `${g.power_w} / ${g.power_cap_w ?? "?"} W`;
    gpuS.fan.v.textContent = g.fan_rpm == null ? (g.fan_pct == null ? "—" : `${g.fan_pct}%`) : `${f.num(g.fan_rpm)} rpm${g.fan_pct != null ? ` · ${g.fan_pct}%` : ""}`;
    gpuS.clocks.v.textContent = `${g.sclk_mhz ?? "—"} / ${g.mclk_mhz ?? "—"} MHz`;
    gpuS.volt.v.textContent = g.vddgfx_mv == null ? "—" : `${g.vddgfx_mv} mV`;
    const vp = g.vram_total ? (100 * g.vram_used) / g.vram_total : null;
    vramBar.firstChild.style.width = `${vp ?? 0}%`;
    vramBar.firstChild.style.background = vp > 98.5 ? css("--crit") : "";
    const cards = g.gpus || [];
    const multi = cards.length > 1;
    gpuSingle.hidden = multi;
    gpuMulti.hidden = !multi;
    if (multi) gpuMulti.replaceChildren(...cards.map((x, i) => gpuPanel(x, i)));
    gpuSub.textContent = cards.length ? cards.map((x) => x.name || x.vendor).join(" + ").replace(/NVIDIA GeForce /g, "") : "";
    vramText.textContent = g.vram_total ? `${f.bytes(g.vram_used)} / ${f.bytes(g.vram_total)} · ${f.pct(vp)}` : "—";
    const mp = mem.total ? (100 * mem.used) / mem.total : null;
    memG.set(mp, f.pct(mp), "ram used", tone(mp, 85, 95));
    memS.swap.v.textContent = mem.swap_total ? `${f.bytes(mem.swap_used)} / ${f.bytes(mem.swap_total, 0)}` : "—";
    memS.disk.v.textContent = mem.disk_total ? `${f.bytes(mem.disk_used, 0)} / ${f.bytes(mem.disk_total, 0)}` : "—";
    memS.rx.v.textContent = f.rate(m.net?.rx_bps);
    memS.tx.v.textContent = f.rate(m.net?.tx_bps);
    memS.ollama.v.textContent = f.bytes(cg["lato-llm.service"]?.rss ?? cg["ollama.service"]?.rss);
    memS.bot.v.textContent = f.bytes(cg["latochan.service"]?.rss);
  }

  function renderState(s) {
    if (!s) return;
    const cfg = store.config || {};
    const now = store.serverNow();
    const bot = s.services?.[cfg.bot_unit];
    k.bot.set(bot ? (bot.active === "active" ? "online" : bot.active) : "—", "",
      bot?.since ? `up ${f.duration(now - bot.since)}${bot.restarts ? ` · ${bot.restarts} auto-restarts` : ""}` : "",
      bot ? (bot.active === "active" ? "ok" : "crit") : null);
    const eng = s.engine || {};
    if (eng.backend === "openai") {            // llama.cpp (Ollama migration): one model, loaded at start
      const busy = (eng.slots || []).filter((x) => x.busy).length;
      k.model.set(eng.ok ? (eng.model || eng.alias || "llama.cpp") : "engine down", "",
        eng.ok ? `llama.cpp · ctx ${f.num(eng.ctx)} · ${eng.total_slots ?? "?"} slots${busy ? `, ${busy} busy` : ""}${eng.embed_ok === false ? " · memory search down" : ""}`
          : (eng.error || "lato-llm isn't answering"),
        eng.ok ? (eng.embed_ok === false ? "warn" : null) : "crit");
    } else {
      const loaded = s.ollama?.loaded || [];
      const main = loaded[0];
      k.model.set(main ? main.name.replace(":latest", "") : (s.ollama?.ok === false ? "API down" : "none loaded"), "",
        `${s.settings?.live_model ? `latochan uses ${s.settings.live_model} · ` : ""}${main ? `${f.bytes(main.vram)} VRAM · ctx ${f.num(main.ctx)}` : "loads on next message"}`,
        main ? null : (s.ollama?.ok === false ? "crit" : "warn"));
    }
    const llm = s.stats?.llm || {};
    k.speed.set(llm.last?.gen_tps != null ? llm.last.gen_tps.toFixed(1) : "—", "tok/s",
      `avg ${llm.gen_tps != null ? llm.gen_tps.toFixed(1) : "—"} · prompt ${llm.prompt_tps != null ? llm.prompt_tps.toFixed(0) : "—"} tok/s`);
    k.tokens.set(f.compact((llm.prompt_tokens || 0) + (llm.gen_tokens || 0)), "",
      `${f.compact(llm.prompt_tokens)} in · ${f.compact(llm.gen_tokens)} out · ${llm.calls || 0} calls`);
    const b = s.stats?.bot || {};
    k.replies.set(f.num(b.replied), "", `${b.in || 0} in · ${b.quiet || 0} skipped · ${b.fire || 0} escalated · avg ${b.reply_avg_s ?? "—"}s`);
    const crit = s.alerts.filter((a) => a.level === "crit").length, warnN = s.alerts.filter((a) => a.level === "warn").length;
    k.health.set(crit ? `${crit} critical` : warnN ? `${warnN} warning${warnN > 1 ? "s" : ""}` : "all good", "",
      s.settings?.thinking ? "thinking mode ON" : "thinking mode off", crit ? "crit" : warnN ? "warn" : "ok");

    // alerts
    if (!s.alerts.length) {
      alertsBox.replaceChildren(h("div", { class: "all-good" }, icon(CHECK), "Everything looks healthy"),
        h("div", { class: "muted small section-gap" }, `Ollama API ${s.ollama?.latency_ms != null ? f.ms(s.ollama.latency_ms) : "—"} · `,
          `${s.stats?.api?.health?.count ?? 0} health checks · telemetry every ${cfg.sample_interval || 2}s`));
    } else {
      alertsBox.replaceChildren(...s.alerts.map((a) => h("div", { class: "alert", dataset: { level: a.level } }, h("span"),
        h("div", {}, h("div", { class: "alert-title" }, a.title), a.detail ? h("div", { class: "alert-detail" }, a.detail) : null),
        h("div", { class: "alert-time" }, a.since ? f.hm(a.since) : ""))));
    }

    // live inference
    const inf = s.inflight, pend = s.pending_reply;
    let phase = "idle";
    if (inf) phase = inf.phase;
    else if (pend) phase = "waiting";
    infer.dataset.phase = phase;
    if (inf) {
      const el = now - inf.started;
      const titles = { queued: "Request queued", prompt: "Reading the prompt", generating: "Generating reply", finishing: "Finishing" };
      inferTitle.textContent = titles[inf.phase] || inf.phase;
      inferSub.textContent = `task ${inf.task} · ${f.duration(el)}${inf.prompt_tps ? ` · ${inf.prompt_tps.toFixed(0)} tok/s prompt` : ""}`;
      prog.classList.toggle("indeterminate", inf.phase !== "prompt");
      prog.firstChild.style.width = inf.phase === "prompt" ? `${(inf.progress || 0) * 100}%` : "";
    } else if (pend) {
      inferTitle.textContent = "Waiting for the model";
      inferSub.textContent = `${pend.who || "?"} · ${f.duration(now - pend.since)}`;
      prog.classList.add("indeterminate");
    } else {
      inferTitle.textContent = "Idle";
      inferSub.textContent = s.stats?.llm?.last ? `last request ${f.ago(s.stats.llm.last.ts, now)}` : "waiting for messages";
      prog.classList.remove("indeterminate");
      prog.firstChild.style.width = "0";
    }
    const last = s.stats?.llm?.last;
    const ctxMax = inf?.ctx || last?.ctx || cfg.num_ctx || 8192;
    const ctxUsed = inf?.prompt_tokens || last?.ctx_used;
    const cp = ctxUsed ? (100 * ctxUsed) / ctxMax : 0;
    ctxBar.firstChild.style.width = `${cp}%`;
    ctxBar.firstChild.style.background = cp > 90 ? css("--warn") : "";
    ctxText.textContent = ctxUsed ? `${f.num(ctxUsed)} / ${f.num(ctxMax)} tokens` : "—";
    if (last) {
      const items = [["Prompt", `${f.num(last.prompt_tokens)} tok @ ${last.prompt_tps?.toFixed(0) ?? "—"}/s`],
        ["Output", `${f.num(last.gen_tokens)} tok @ ${last.gen_tps?.toFixed(1) ?? "—"}/s`],
        ["Total", f.ms(last.total_ms)], ["Source", last.source === "cli" ? "brain CLI" : "LatoChan"]];
      lastGen.replaceChildren(...items.map(([kk, vv]) => h("div", { class: "stat" }, h("div", { class: "k" }, kk), h("div", { class: "v" }, vv))));
    }

    // services
    svcList.replaceChildren(...(cfg.units || []).map((u) => {
      const sv = s.services?.[u];
      const st = sv?.active || "unknown";
      const t = st === "active" ? "ok" : st === "failed" ? "crit" : st === "inactive" && sv?.result === "success" ? "" : "warn";
      return h("div", { class: "list-row svc-row" }, h("span", { class: "svc-name", title: u }, u),
        h("span", { class: "muted small num" }, sv?.since && st === "active" ? f.duration(now - sv.since) : sv?.sub || ""),
        pill(st === "inactive" && sv?.result === "success" ? "done" : st, t));
    }));
  }

  function renderLastMessage() {
    const lastInEv = store.logs.findLast((e) => e.kind === "in");
    const lastRaw = store.logs.findLast((e) => e.kind === "raw");
    if (!lastInEv) return;
    lastIn.replaceChildren(...[
      h("div", {}, h("span", { class: "who" }, `${lastInEv.data?.who || "?"} · #${lastInEv.data?.channel || "?"} · ${f.time(lastInEv.ts)}`)),
      h("div", {}, lastInEv.data?.text || lastInEv.text),
      lastRaw && lastRaw.ts >= lastInEv.ts ? h("div", { class: "reply section-gap" }, `↳ ${lastRaw.data?.reply ?? lastRaw.text}`) : null,
    ].filter(Boolean));
  }

  function renderGens() {
    speedChart.setPoints(store.generations.map((g) => ({ ...g, t: g.ts })));
    const hourly = store.state?.stats?.hourly || [];
    hourlyChart.setBars(hourly.map((b) => ({
      label: `${f.hm(b.t)}–${f.hm(b.t + 3600)}`, axis: f.hm(b.t), values: [b.prompt, b.gen], tip: [`${b.calls} requests`],
    })));
  }

  function renderApi() {
    const calls = store.apiCalls.slice(-7).reverse();
    apiList.replaceChildren(...(calls.length ? calls.map((c) => h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr auto auto" } },
      h("span", { class: `svc-tag ${c.service}` }, c.service),
      h("span", { class: "ellipsis mono small", title: c.detail || c.path }, `${c.method} ${c.path}`),
      h("span", { class: `code-status s${String(c.status)[0]}` }, c.status || "ERR"),
      h("span", { class: "muted small num" }, c.latency_ms != null ? f.ms(c.latency_ms) : f.hm(c.ts)))) : [h("div", { class: "empty" }, "No calls yet")]));
    const errs = store.logs.filter((e) => e.level === "error" || e.level === "warn").slice(-7).reverse();
    errList.replaceChildren(...(errs.length ? errs.map((e) => h("div", { class: "list-row", style: { gridTemplateColumns: "auto 1fr auto" } },
      pill(e.level, e.level === "error" ? "crit" : "warn"),
      h("span", { class: "ellipsis small", title: e.text }, e.text),
      h("span", { class: "muted small num" }, f.hm(e.ts)))) : [h("div", { class: "empty" }, "Nothing logged at warning level or above 🎉")]));
  }

  async function refreshBotAlerts() {
    if (document.hidden) return;
    let d;
    try { d = await api.get("/api/bot-alerts"); } catch (e) {
      botAlertsState.replaceChildren(pill("can't read", "warn"));
      botAlertsList.replaceChildren(h("div", { class: "empty" }, `Couldn't read her alerts: ${e.message || e}`));
      return;
    }
    botAlertsState.replaceChildren(d.enabled === true ? pill("on", "ok") : d.enabled === false ? pill("off", "warn") : pill("unknown"));
    botAlertsList.replaceChildren(...(d.enabled === false
      ? [h("div", { class: "empty" }, "Alerts are switched off: she won't DM you. Settings → Modules → Alerts."), ...alertRows(d)]
      : alertRows(d)));
    const c = d.check || {};
    checkState.replaceChildren(!c.installed ? pill("not installed", "crit")
      : c.fresh ? pill(`updated ${f.duration(c.age_s)} ago`, "ok") : pill(`no report for ${f.duration(c.age_s)}`, "crit"));
    checkBox.replaceChildren(...checkRows(d));
  }
  refreshBotAlerts();
  setInterval(refreshBotAlerts, 60_000);
  refreshPlay();
  refreshWatched();                          // once per page load: an open row would close on every refresh
  setInterval(refreshPlay, 5 * 60_000);
  refreshState();
  setInterval(refreshState, 60_000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { refreshBotAlerts(); refreshPlay(); refreshState(); } });

  store.on("metrics", renderMetrics);
  store.on("state", (s) => { renderState(s); renderGens(); });
  store.on("gen", renderGens);
  store.on("api", renderApi);
  store.on("log", (e) => { if (e.kind === "in" || e.kind === "raw") renderLastMessage(); if (e.level === "error" || e.level === "warn") renderApi(); });
  store.on("snapshot", () => { renderMetrics(); renderGens(); renderApi(); renderLastMessage(); });
}
