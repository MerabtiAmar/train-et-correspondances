// Model monitoring page (modeles.html). Reads model/history.json (one entry per retrain, with
// the held-out evaluation) and model/monitoring.json (the published models scored each day on a
// day they never saw), both written by the nightly job (tc.learn.monitor). Plain SVG charts, no
// dependency.

import { startAnalytics } from "./analytics.mjs";

const SVG = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
const REFRESH_MS = 10 * 60 * 1000;
const COLORS = { observed: "var(--s-obs)", plan: "var(--s-plan)", table: "var(--s-table)", live: "var(--s-live)", live2: "var(--s-live2)", live3: "var(--s-live3)" };

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) if (c != null && c !== false && c !== "") node.append(c instanceof Node ? c : String(c));
  return node;
}

function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) node.setAttribute(k, v);
  for (const c of children.flat()) if (c != null) node.append(c instanceof Node ? c : String(c));
  return node;
}

// ---- formatting (French) -----------------------------------------------------------------------

const num = (x, d = 1) => x.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });
export const pct = (x, d = 1) => (x == null || Number.isNaN(x) ? "–" : `${num(100 * x, d)} %`);
export const pts = (x, d = 1) => (x == null || Number.isNaN(x) ? "–" : `${num(100 * x, d)} pt`);
export const signed = (x, d = 1) => (x == null || Number.isNaN(x) ? "–" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${num(Math.abs(100 * x), d)} %`);
export const auc = (x) => (x == null ? "–" : num(x, 3));
export const dayLabel = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

/** Share missed among the connections a model was scored on, from its reliability bins. */
export const observedShare = (bins) => bins.reduce((a, [c, , o]) => a + c * o, 0) / bins.reduce((a, [c]) => a + c, 0);

/** Precision shown on the page: share of right answers when risks of 50 % and more count as
 *  "missed" (exact from the bins: their edges include 50 %), next to "it always holds". */
export function accuracy(score) {
  if (!score?.bins?.length) return null;
  const n = score.bins.reduce((a, [c]) => a + c, 0);
  return score.bins.reduce((a, [c, p, o]) => a + c * (p >= 0.5 ? o : 1 - o), 0) / n;
}
const paris = (iso, opts) => new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", ...opts }).format(new Date(iso));
export const runLabel = (iso) => paris(iso, { day: "2-digit", month: "2-digit" });
const runTitle = (iso) => paris(iso, { weekday: "long", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Why the booking-time model was not published (null when it was), from the gate it was judged
 *  with (tc.learn.plan_model.passes_gate; older runs had a single 2-point calibration bound). */
export function gateReason(plan) {
  if (!plan || plan.enabled) return null;
  const g = plan.gate ?? { brier_gain_min: 0.01, ece_max: 0.02 };
  if (plan.brier_gain < g.brier_gain_min) return `pas assez plus précis que le taux simple (${signed(plan.brier_gain)}, minimum ${signed(g.brier_gain_min)})`;
  const limit = g.ece_good == null ? g.ece_max
    : Math.min(Math.max(g.ece_good, plan.ece_rate_table + g.ece_vs_rate_table_max), g.ece_max);
  return `calibration insuffisante (écart ${pts(plan.ece)}, limite ${pts(limit)})`;
}

/** Up to `count` round tick values covering [lo, hi]. */
export function niceTicks(lo, hi, count = 4) {
  if (!(hi > lo)) [lo, hi] = [lo - 0.01, hi + 0.01];
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw);
  const first = Math.floor(lo / step) * step;
  const ticks = [];
  for (let t = first; t <= hi + step * 1e-9; t += step) ticks.push(Math.round(t / step) * step);
  if (ticks[ticks.length - 1] < hi) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

// ---- charts ------------------------------------------------------------------------------------

const redraws = [];

/** Line chart over categories (days or retrains): legend buttons hide/show a series, pointer or
 *  touch shows the values of the nearest category. series: [{name, color, values, dash, marker}]
 *  with values aligned on labels (null = no value); marker(i) -> "dot" | "hollow" | null. */
function lineChart({ labels, titles, series, fmt, yMin, yMax, height = 210, note }) {
  const hidden = new Set();
  const plot = el("div", { class: "plot" });
  const legend = el("div", { class: "legend" }, series.map((s, k) =>
    el("button", { type: "button", class: "key", "aria-pressed": "true", onclick: (e) => {
      if (hidden.has(k)) hidden.delete(k);
      else if (hidden.size < series.length - 1) hidden.add(k);
      e.currentTarget.setAttribute("aria-pressed", String(!hidden.has(k)));
      draw();
    } }, el("span", { class: `swatch${s.dash ? " dashed" : ""}`, style: `--c:${s.color}` }), s.name)));
  function draw() {
    const w = Math.max(260, plot.clientWidth || 600);
    const h = height;
    const m = { l: 48, r: 14, t: 12, b: 28 };
    const shown = series.filter((_, k) => !hidden.has(k));
    const vals = shown.flatMap((s) => s.values.filter((v) => v != null));
    let lo = yMin ?? (vals.length ? Math.min(...vals) : 0);
    let hi = yMax ?? (vals.length ? Math.max(...vals) : 1);
    const ticks = niceTicks(lo, hi, 4);
    lo = Math.min(lo, ticks[0]);
    hi = Math.max(hi, ticks[ticks.length - 1]);
    const n = labels.length;
    const x = (i) => (n === 1 ? (m.l + w - m.r) / 2 : m.l + (i * (w - m.l - m.r)) / (n - 1));
    const y = (v) => m.t + (h - m.t - m.b) * (1 - (v - lo) / (hi - lo || 1));
    const g = svg("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": series.map((s) => s.name).join(", ") });
    for (const t of ticks) {
      g.append(svg("line", { x1: m.l, x2: w - m.r, y1: y(t), y2: y(t), class: "grid" }),
        svg("text", { x: m.l - 6, y: y(t) + 4, class: "ylab", "text-anchor": "end" }, fmt(t)));
    }
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((w - m.l - m.r) / 52))));
    labels.forEach((lab, i) => {
      if (i % every === 0 || i === n - 1) g.append(svg("text", { x: x(i), y: h - 8, class: "xlab", "text-anchor": "middle" }, lab));
    });
    for (const s of shown) {
      let d = "";
      let pen = false;
      s.values.forEach((v, i) => {
        if (v == null) { pen = false; return; }
        d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
        pen = true;
      });
      g.append(svg("path", { d, class: "line", stroke: s.color, "stroke-dasharray": s.dash ? "6 4" : null }));
      s.values.forEach((v, i) => {
        const mk = v == null ? null : s.marker ? s.marker(i) : n <= 40 ? "dot" : null;
        if (mk) g.append(svg("circle", { cx: x(i), cy: y(v), r: mk === "hollow" ? 3.6 : 2.8, class: mk, stroke: s.color, fill: mk === "hollow" ? "var(--card)" : s.color }));
      });
    }
    const guide = svg("line", { y1: m.t, y2: h - m.b, class: "guide", visibility: "hidden" });
    g.append(guide);
    const tip = el("div", { class: "charttip", hidden: true });
    const show = (evt) => {
      const r = g.getBoundingClientRect();
      const i = Math.max(0, Math.min(n - 1, Math.round(((evt.clientX - r.left - m.l) / (w - m.l - m.r || 1)) * (n - 1))));
      guide.setAttribute("x1", x(i));
      guide.setAttribute("x2", x(i));
      guide.setAttribute("visibility", "visible");
      tip.replaceChildren(el("strong", {}, titles[i]), ...shown.map((s) =>
        el("div", {}, el("span", { class: `swatch${s.dash ? " dashed" : ""}`, style: `--c:${s.color}` }), `${s.name} : `, el("b", {}, s.values[i] == null ? "–" : fmt(s.values[i])))));
      tip.hidden = false;
      const left = x(i) > w / 2;
      tip.style.left = left ? "auto" : `${x(i) + 12}px`;
      tip.style.right = left ? `${w - x(i) + 12}px` : "auto";
    };
    g.addEventListener("pointermove", show);
    g.addEventListener("pointerdown", show);
    g.addEventListener("pointerleave", () => { tip.hidden = true; guide.setAttribute("visibility", "hidden"); });
    plot.replaceChildren(g, tip);
  }
  redraws.push(draw);
  requestAnimationFrame(draw);
  return el("div", { class: "chart" }, legend, plot, note ? el("p", { class: "note" }, note) : "");
}

/** Reliability curve of one day: per risk bin, mean predicted (x) vs share missed (y); on the
 *  diagonal = well calibrated. Point area ~ number of connections. */
function reliabilityChart(entry) {
  const plot = el("div", { class: "plot square" });
  const models = [["plan", "Modèle avant réservation", COLORS.plan], ["rate_table", "Taux simple", COLORS.table], ["live", "Modèle jour même", COLORS.live]]
    .filter(([k]) => entry[k]?.bins?.length);
  function draw() {
    const w = Math.min(Math.max(260, plot.clientWidth || 360), 420);
    const h = w;
    const m = { l: 46, r: 12, t: 10, b: 36 };
    const pairs = models.flatMap(([k]) => entry[k].bins);
    const total = (k) => entry[k].bins.reduce((a, [c]) => a + c, 0);
    const main = models.flatMap(([k]) => entry[k].bins.filter(([c]) => c >= 0.005 * total(k)));
    // square-root scale: most connections sit under 20 %, the live model goes up to 80 %+
    const peak = Math.max(0.2, ...main.map(([, p, o]) => Math.max(p, o)));
    const max = [0.2, 0.3, 0.5, 0.75, 1].find((v) => v >= peak) ?? 1;
    const top = [0, 0.02, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8, 1].filter((v) => v <= max);
    if (top[top.length - 1] < max) top.push(max);
    const outside = pairs.filter(([, p, o]) => p > max || o > max).reduce((a, [c]) => a + c, 0);
    const x = (v) => m.l + (w - m.l - m.r) * Math.sqrt(v / max);
    const y = (v) => m.t + (h - m.t - m.b) * (1 - Math.sqrt(v / max));
    const biggest = Math.max(...pairs.map(([c]) => c));
    const g = svg("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": "Courbe de calibration" });
    for (const t of top) {
      g.append(svg("line", { x1: m.l, x2: w - m.r, y1: y(t), y2: y(t), class: "grid" }),
        svg("text", { x: m.l - 6, y: y(t) + 4, class: "ylab", "text-anchor": "end" }, pct(t, 0)),
        svg("text", { x: x(t), y: h - 18, class: "xlab", "text-anchor": "middle" }, pct(t, 0)));
    }
    g.append(svg("line", { x1: x(0), y1: y(0), x2: x(max), y2: y(max), class: "diag" }),
      svg("text", { x: (m.l + w - m.r) / 2, y: h - 3, class: "xlab", "text-anchor": "middle" }, "risque annoncé"),
      svg("text", { x: 12, y: (m.t + h - m.b) / 2, class: "ylab", "text-anchor": "middle", transform: `rotate(-90 12 ${(m.t + h - m.b) / 2})` }, "part réellement ratée"));
    for (const [k, name, color] of models) {
      const bins = entry[k].bins;
      const inside = bins.filter(([, p, o]) => p <= max && o <= max);
      g.append(svg("path", { d: inside.map(([, p, o], i) => `${i ? "L" : "M"}${x(p).toFixed(1)},${y(o).toFixed(1)}`).join(""), class: "line thin", stroke: color }));
      for (const [c, p, o] of inside) {
        g.append(svg("circle", { cx: x(p), cy: y(o), r: 2.5 + 7 * Math.sqrt(c / biggest), fill: color, class: "bubble" },
          svg("title", {}, `${name} — annoncé ${pct(p)}, observé ${pct(o)} (${c.toLocaleString("fr-FR")} correspondances)`)));
      }
    }
    plot.replaceChildren(g);
    extra.textContent = outside ? ` ${outside.toLocaleString("fr-FR")} correspondances à risque plus élevé ne tiennent pas dans le cadre (voir l'info-bulle des points).` : "";
  }
  const extra = el("span");
  redraws.push(draw);
  requestAnimationFrame(draw);
  return el("div", { class: "chart" },
    el("div", { class: "legend static" }, models.map(([, name, color]) => el("span", { class: "key" }, el("span", { class: "swatch", style: `--c:${color}` }), name))),
    plot, el("p", { class: "note" }, "Chaque point regroupe les correspondances d'une même tranche de risque annoncé (axes en racine carrée pour étaler les petits risques). Sur la diagonale, le risque annoncé est exactement celui observé ; au-dessus, le modèle sous-estime ; en dessous, il surestime.", extra));
}

// ---- page --------------------------------------------------------------------------------------

const state = { history: [], days: [], range: 30, day: null, checkedAt: null };

const panel = (title, ...content) => el("div", { class: "panel" }, typeof title === "string" ? el("h3", {}, title) : title, content);

async function load() {
  const get = (f) => fetch(`model/${f}?t=${Date.now()}`, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null), () => null);
  const [history, monitoring, punct] = await Promise.all([get("history.json"), get("monitoring.json"), get("punctuality.json")]);
  state.punct = punct;
  state.history = history?.runs ?? [];
  state.days = monitoring?.entries ?? [];
  state.checkedAt = new Date();
  if (!state.days.some((e) => e.day === state.day)) state.day = state.days.at(-1)?.day ?? null;
  render();
}

function within(list, key) {
  if (!Number.isFinite(state.range) || !list.length) return list;
  const last = new Date(key(list.at(-1)));
  return list.filter((e) => last - new Date(key(e)) <= (state.range - 1) * 86400000);
}

function card(title, status, big, bigLabel, rows, foot) {
  return el("section", { class: "card" },
    el("div", { class: "card-head" }, el("h2", {}, title), status),
    big ? el("div", { class: "big" }, big) : "",
    big ? el("div", { class: "biglabel" }, bigLabel) : "",
    el("dl", {}, rows.map(([k, v, tip]) => [el("dt", tip ? { title: tip } : {}, k), el("dd", {}, v)])),
    foot ? el("p", { class: "note" }, foot) : "");
}

/** Train punctuality per station (tc.learn.punctuality): announced vs observed on held-out days. */
function punctCard(ho) {
  if (!ho?.events) return "";
  const row = (label, e, tip) => [label, `annoncé ${pct(e.predicted)} · observé ${pct(e.observed)} · écart ${pts(e.ece)}`, tip];
  return card("Ponctualité des trains", el("span", { class: "pill ok" }, "En ligne"),
    signed(ho.gain_vs_line), "d'erreur en moins que la moyenne de la ligne (relatif)",
    [
      row("Retard de 5 min ou plus, ou supprimé", ho.events.late_5, "Part annoncée en moyenne, part observée, et écart de calibration (écart moyen par tranche de risque)."),
      row("15 min ou plus, ou supprimé", ho.events.late_15),
      row("Supprimé", ho.events.cancelled),
      ["Évalué sur", `${dayLabel(ho.days[0])} → ${dayLabel(ho.days.at(-1))} · ${num(ho.stops / 1e3, 0)} k arrivées en gare`],
    ],
    "Affichée sous chaque trajet direct et dans le détail de chaque train : ce qui est arrivé à ce train dans cette gare ces 4 dernières semaines. Évaluée sur les 4 derniers jours, mis de côté.");
}

/** "En bref": what the site announced vs what happened, per 100 connections or arrivals, with a
 *  verdict in words (shape + word, docs/DESIGN.md). */
export function briefFacts(days, punct) {
  const shown = (e) => (e.plan?.enabled ? e.plan : e.rate_table).predicted;
  const per100 = (x) => Math.round(100 * x);
  const judge = (observed, announced) => {
    const gap = Math.abs(per100(observed) - per100(announced));
    return gap <= 2 ? ["Annonce juste", "ok"] : gap <= 5 ? ["Petit écart", "late"] : ["Écart important", "bad"];
  };
  const out = [];
  const last = days.at(-1);
  if (last) {
    out.push({ kicker: `Le ${dayLabel(last.day)}`, figure: per100(last.missed_rate), unit: "correspondances ratées sur 100",
      text: `Le site en annonçait ${per100(shown(last))} sur 100.`, verdict: judge(last.missed_rate, shown(last)) });
  }
  const week = days.slice(-7);
  if (week.length > 1) {
    const mean = (f) => week.reduce((a, e) => a + f(e), 0) / week.length;
    out.push({ kicker: `Les ${week.length} derniers jours`, figure: per100(mean((e) => e.missed_rate)), unit: "ratées sur 100, en moyenne",
      text: `Le site en annonçait ${per100(mean(shown))} sur 100.`, verdict: judge(mean((e) => e.missed_rate), mean(shown)) });
  }
  const late = punct?.held_out?.events?.late_15;
  if (late) {
    out.push({ kicker: "Retards des trains", figure: per100(late.observed), unit: "arrivées sur 100 en gros retard ou supprimées",
      text: `Le site en annonçait ${per100(late.predicted)} sur 100 (gros retard : 15 min ou plus).`, verdict: judge(late.observed, late.predicted) });
  }
  return out;
}

function renderBrief() {
  const facts = briefFacts(state.days, state.punct);
  $("brief").replaceChildren(...(facts.length ? facts.map((f) => el("div", { class: "fact" },
    el("p", { class: "kicker" }, f.kicker),
    el("p", { class: "figure" }, el("strong", {}, String(f.figure)), ` ${f.unit}`),
    el("p", { class: "muted" }, f.text),
    el("span", { class: `badge ${f.verdict[1]}` }, el("span", { class: `d d-${f.verdict[1]}` }), f.verdict[0])))
    : [el("p", { class: "muted" }, "Pas encore de jour contrôlé.")]));
}

function render() {
  redraws.length = 0;
  renderBrief();
  const run = state.history.at(-1);
  const day = state.days.at(-1);
  if (!run) {
    $("content").replaceChildren(el("p", { class: "muted" }, "Pas encore de données de suivi."));
    return;
  }
  $("updated").textContent = `Dernier réentraînement : ${runTitle(run.trained_at)} · données du ${dayLabel(run.data_days[0])} au ${dayLabel(run.data_days[1])} · ${num(run.pairs / 1e6, 2)} M correspondances. Vérifié à ${state.checkedAt.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}.`;
  const plan = run.plan;
  const live = run.live?.by_question_time ?? {};
  const reason = gateReason(plan);
  const shown = (e) => (e.plan?.enabled ? e.plan : e.rate_table);

  const cards = el("div", { class: "cards" },
    card("Avant réservation",
      plan ? el("span", { class: `pill ${plan.enabled ? "ok" : "warn"}` }, plan.enabled ? "En ligne" : "Hors ligne · garde-fou") : "",
      plan ? signed(plan.brier_gain) : null, "d'erreur en moins que le taux simple (relatif)",
      plan ? [
        ["Écart de calibration", `${pts(plan.ece)} (taux simple ${pts(plan.ece_rate_table)})`, "Écart moyen entre risque annoncé et part réellement ratée. Plus bas = mieux."],
        ["Classement (AUC)", `${auc(plan.auc)} (taux simple ${auc(plan.auc_rate_table)})`, "Capacité à classer les correspondances de la plus sûre à la plus fragile. 0,5 = hasard, 1 = parfait."],
        ["Évalué sur", `${dayLabel(plan.days[0])} → ${dayLabel(plan.days[1])} · ${num(plan.pairs / 1e3, 0)} k correspondances`],
      ] : [],
      reason ? `Le site affiche le taux simple : ${reason}.` : "Utilisé pour les correspondances à plus d'une heure."),
    card("Jour même (moins d'1 h avant)", el("span", { class: "pill ok" }, "En ligne"),
      signed(live["1-15 min"]?.brier_gain_vs_margin_rule), "d'erreur en moins que la règle de la marge, à 1-15 min (relatif)",
      Object.entries(live).map(([k, v]) => [`À ${k.replace(" min", " min")}`, `${signed(v.brier_gain_vs_margin_rule)} · écart ${pts(v.ece)} · AUC ${auc(v.auc)}`]),
      "Comparé à la règle de la marge (part ratée pour la même marge). Utilise les retards en direct et, depuis le 11/12, les alertes SNCF."),
    punctCard(state.punct?.held_out),
    day ? card(`Contrôle du ${dayLabel(day.day)}`, el("span", { class: "pill neutral" }, "jour jamais vu"),
      pct(day.missed_rate), "des correspondances ratées",
      [
        ["Le site annonçait", `${pct(shown(day).predicted)} (${day.plan?.enabled ? "modèle" : "taux simple"})`],
        ["Précision (bonnes réponses)", `jour même ${pct(accuracy(day.live))} · avant réservation ${pct(accuracy(day.plan))} · taux simple ${pct(accuracy(day.rate_table))}`,
          "Part des correspondances bien prédites (ratée ou tenue), en disant « ratée » dès 50 % de risque annoncé."],
        ["Sans modèle : toujours « ça passe »", pct(1 - day.missed_rate), "Ce qu'on obtiendrait sans aucun modèle, en répondant « votre correspondance passera » à tout le monde : on a juste chaque fois qu'elle a tenu. Un modèle utile doit faire mieux."],
        ["Modèle avant réservation", day.plan ? `annonçait ${pct(day.plan.predicted)} · écart ${pts(day.plan.ece)}` : "–"],
        ["Taux simple", `annonçait ${pct(day.rate_table.predicted)} · écart ${pts(day.rate_table.ece)}`],
        ["Modèle jour même", day.live ? `écart ${pts(day.live.ece)} · AUC ${auc(day.live.auc)}` : "–"],
      ], `${day.pairs.toLocaleString("fr-FR")} correspondances observées ce jour-là.`) : "",
    card("Données d'entraînement", null, num(run.pairs / 1e6, 2), "M correspondances",
      [["Période", `${dayLabel(run.data_days[0])} → ${dayLabel(run.data_days[1])}`],
        ["Réentraînements suivis", String(state.history.length)],
        ["Jours contrôlés", String(state.days.length)]]));

  // daily checks
  const days = within(state.days, (e) => e.day);
  const dl = days.map((e) => dayLabel(e.day));
  const dt = days.map((e) => new Date(`${e.day}T12:00:00Z`).toLocaleDateString("fr-FR", { weekday: "long", day: "2-digit", month: "2-digit" }));
  const dv = (f) => days.map((e) => { try { return f(e) ?? null; } catch { return null; } });
  const published = (i) => (days[i].plan ? (days[i].plan.enabled ? "dot" : "hollow") : null);
  const daily = days.length ? [
    panel("Correspondances ratées : réel et annoncé", lineChart({ labels: dl, titles: dt, fmt: (v) => pct(v), series: [
      { name: "Réellement ratées", color: COLORS.observed, values: dv((e) => e.missed_rate) },
      { name: "Modèle avant réservation", color: COLORS.plan, values: dv((e) => e.plan?.predicted), marker: published },
      { name: "Taux simple", color: COLORS.table, values: dv((e) => e.rate_table?.predicted), dash: true },
    ], note: "Risque moyen annoncé la veille par chaque méthode, comparé à la part réellement ratée. Point plein : modèle publié ; point vide : modèle retenu par le garde-fou (le site affichait alors le taux simple)." })),
    panel("Précision : bonnes réponses (de 0 à 100 %)", lineChart({ labels: dl, titles: dt, fmt: (v) => pct(v), series: [
      { name: "Modèle jour même", color: COLORS.live, values: dv((e) => accuracy(e.live)) },
      { name: "Modèle avant réservation", color: COLORS.plan, values: dv((e) => accuracy(e.plan)), marker: published },
      { name: "Taux simple", color: COLORS.table, values: dv((e) => accuracy(e.rate_table)), dash: true },
      { name: "Sans modèle : toujours « ça passe »", color: COLORS.observed, values: dv((e) => 1 - e.missed_rate), dash: true },
    ], note: "Part des correspondances bien prédites (ratée ou tenue), en disant « ratée » dès 50 % de risque. Comparez à la ligne « sans modèle » (répondre « ça passe » à tout le monde) : comme 9 correspondances sur 10 tiennent, elle est déjà haute ; ce qui compte est l'écart au-dessus d'elle." })),
    panel("Écart de calibration (plus bas = mieux)", lineChart({ labels: dl, titles: dt, fmt: (v) => pts(v), yMin: 0, series: [
      { name: "Modèle avant réservation", color: COLORS.plan, values: dv((e) => e.plan?.ece), marker: published },
      { name: "Taux simple", color: COLORS.table, values: dv((e) => e.rate_table?.ece), dash: true },
      { name: "Modèle jour même", color: COLORS.live, values: dv((e) => e.live?.ece) },
    ], note: "Pour chaque jour, de combien de points le risque annoncé s'écartait en moyenne de la réalité (par tranche de risque). 0 = parfait ; sous 2 points, c'est bon." })),
    panel("Classement AUC (plus haut = mieux)", lineChart({ labels: dl, titles: dt, fmt: (v) => auc(v), series: [
      { name: "Modèle avant réservation", color: COLORS.plan, values: dv((e) => e.plan?.auc), marker: published },
      { name: "Taux simple", color: COLORS.table, values: dv((e) => e.rate_table?.auc), dash: true },
      { name: "Modèle jour même", color: COLORS.live, values: dv((e) => e.live?.auc) },
    ], note: "Capacité à mettre en tête les correspondances qui seront vraiment ratées. 0,5 = au hasard, 1 = parfait. L'écart entre le bleu et l'orange est ce qu'apportent la gare, les trains et l'heure." })),
  ] : [el("p", { class: "muted" }, "Pas encore de jour contrôlé.")];

  const pickDay = state.days.find((e) => e.day === state.day) ?? day;
  const reliability = pickDay ? panel(
    el("div", { class: "rowsel" }, el("h3", {}, "Courbe de calibration du"),
      el("select", { "aria-label": "Jour", onchange: (e) => { state.day = e.target.value; render(); } },
        [...state.days].reverse().map((e) => el("option", { value: e.day, selected: e.day === pickDay.day }, dayLabel(e.day))))),
    reliabilityChart(pickDay)) : "";

  // retrains
  const runs = within(state.history, (r) => r.trained_at);
  const rl = runs.map((r) => runLabel(r.trained_at));
  const rt = runs.map((r) => runTitle(r.trained_at));
  const rv = (f) => runs.map((r) => f(r) ?? null);
  const pub = (i) => (runs[i].plan ? (runs[i].plan.enabled ? "dot" : "hollow") : null);
  const retrains = [
    panel("Avant réservation : erreur en moins que le taux simple (relatif)", lineChart({ labels: rl, titles: rt, fmt: (v) => signed(v), series: [
      { name: "Erreur en moins que le taux simple", color: COLORS.plan, values: rv((r) => r.plan?.brier_gain), marker: pub },
    ], note: "Mesuré sur les 4 derniers jours, mis de côté pendant l'entraînement. Point vide : non publié par le garde-fou." })),
    panel("Avant réservation : écart de calibration", lineChart({ labels: rl, titles: rt, fmt: (v) => pts(v), yMin: 0, series: [
      { name: "Écart de calibration du modèle", color: COLORS.plan, values: rv((r) => r.plan?.ece), marker: pub },
      { name: "Écart du taux simple", color: COLORS.table, values: rv((r) => r.plan?.ece_rate_table), dash: true },
    ], note: "Calibration mesurée au réentraînement, sur les mêmes 4 jours mis de côté. Le garde-fou compare ces deux courbes : le modèle n'est publié que s'il est sous 2 points ou pas plus haut que le taux simple." })),
    panel("Jour même : erreur en moins que la règle de la marge (relatif)", lineChart({ labels: rl, titles: rt, fmt: (v) => signed(v, 0), series: [
      { name: "1-15 min avant", color: COLORS.live, values: rv((r) => r.live?.by_question_time?.["1-15 min"]?.brier_gain_vs_margin_rule) },
      { name: "16-30 min", color: COLORS.live2, values: rv((r) => r.live?.by_question_time?.["16-30 min"]?.brier_gain_vs_margin_rule) },
      { name: "31-60 min", color: COLORS.live3, values: rv((r) => r.live?.by_question_time?.["31-60 min"]?.brier_gain_vs_margin_rule) },
    ], note: "Combien le modèle jour même se trompe moins que la règle de la marge, selon le temps restant avant la correspondance. Plus on est proche, plus les retards en direct en disent long." })),
    panel("Données d'entraînement", lineChart({ labels: rl, titles: rt, fmt: (v) => `${num(v / 1e6, 1)} M`, yMin: 0, series: [
      { name: "Correspondances utilisées", color: COLORS.observed, values: rv((r) => r.pairs) },
    ], note: "Nombre de correspondances observées utilisées à chaque entraînement : il grandit jusqu'à 28 jours de données, puis se stabilise (les plus vieux jours sortent)." })),
  ];

  const table = el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, ["Réentraînement", "Données", "Corresp.", "Avant réservation", "Gain", "Écart (taux)", "AUC (taux)", "Jour même 1-15 / 16-30 / 31-60"].map((h) => el("th", {}, h)))),
    el("tbody", {}, [...state.history].reverse().map((r) => {
      const p = r.plan;
      const q = r.live?.by_question_time ?? {};
      return el("tr", {},
        el("td", {}, runTitle(r.trained_at)),
        el("td", {}, `${dayLabel(r.data_days[0])} → ${dayLabel(r.data_days[1])}`),
        el("td", {}, `${num(r.pairs / 1e6, 2)} M`),
        el("td", {}, p ? el("span", { class: `pill ${p.enabled ? "ok" : "warn"}`, title: gateReason(p) ?? "" }, p.enabled ? "publié" : "retenu") : "–"),
        el("td", {}, p ? signed(p.brier_gain) : "–"),
        el("td", {}, p ? `${pts(p.ece)} (${pts(p.ece_rate_table)})` : "–"),
        el("td", {}, p ? `${auc(p.auc)} (${auc(p.auc_rate_table)})` : "–"),
        el("td", {}, ["1-15 min", "16-30 min", "31-60 min"].map((k) => signed(q[k]?.brier_gain_vs_margin_rule, 0)).join(" / ")));
    }))));

  $("content").replaceChildren(
    cards,
    el("section", { class: "block" }, el("h2", {}, "Contrôle quotidien"), el("p", { class: "muted" }, "Chaque nuit, les modèles publiés la veille sont évalués sur la journée qui vient de se terminer, qu'ils n'avaient jamais vue."), el("div", { class: "grid" }, daily, reliability)),
    el("section", { class: "block" }, el("h2", {}, "Réentraînements"), el("p", { class: "muted" }, "À chaque réentraînement (chaque nuit), sur les 4 derniers jours mis de côté."), el("div", { class: "grid" }, retrains)),
    el("section", { class: "block" }, el("h2", {}, "Historique des réentraînements"), table));
  for (const b of document.querySelectorAll("[data-range]")) b.setAttribute("aria-pressed", String(Number(b.dataset.range) === state.range || (b.dataset.range === "all" && !Number.isFinite(state.range))));
}

function init() {
  for (const b of document.querySelectorAll("[data-range]")) {
    b.addEventListener("click", () => {
      state.range = b.dataset.range === "all" ? Infinity : Number(b.dataset.range);
      render();
    });
  }
  $("refresh").addEventListener("click", load);
  // charts inside the closed "Détails techniques" have no width yet: draw them when it opens
  $("tech").addEventListener("toggle", (e) => { if (e.target.open) redraws.forEach((d) => d()); });
  if (location.hash === "#tech") $("tech").open = true;
  let pending = 0;
  window.addEventListener("resize", () => {
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(() => redraws.forEach((d) => d()));
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - state.checkedAt > REFRESH_MS) load(); });
  setInterval(load, REFRESH_MS);
  load();
}

if (typeof document !== "undefined") {
  init();
  startAnalytics();
}
