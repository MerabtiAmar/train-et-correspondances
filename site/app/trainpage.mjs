// Page per train (train.html?n=6611): its runs today and the next 2 days with live delays, SNCF
// alerts and its punctuality at each station, then how it ended each of the last archived days.
import { indexAlerts, tripAlerts } from "./alerts.mjs";
import { startAnalytics } from "./analytics.mjs";
import { ALARM_MIN, calendar, googleLink, rideEvent, saveIcs } from "./ics.mjs";
import { ALERTS_URL, decodeFeed, FEED_URL, prepare } from "./core.mjs";
import { liveRun, parisMidnight } from "./plan.mjs";
import { lookup, punctLine, punctSentence, shardOf, shares } from "./punctuality.mjs";
import { arrOf, dayClass, dayOutcome, dayText, depOf, liveStops, liveSummary, nextDays, recentOf, recentSentence, runsOf, trainNumberOf } from "./train.mjs";

const $ = (id) => document.getElementById(id);
const nowS = () => Date.now() / 1000;
const ymd = (epoch) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(epoch * 1000)).replaceAll("-", "");
const minText = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}${m >= 1440 ? " (J+1)" : ""}`;
const duration = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);
const json = (url) => fetch(url).then((r) => (r.ok ? r.json() : null), () => null);
const SHORT = { "Train TER": "TER", INTERCITES: "Intercités", "INTERCITES de nuit": "Intercités de nuit" };
const LIVE_EVERY = 120; // seconds between two reads of the live feed
const CLASSES = [["ok", "à l'heure"], ["5", "5 à 15 min"], ["15", "15 min ou plus"], ["x", "supprimé"]];

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false && c !== "") node.append(c instanceof Node ? c : String(c));
  return node;
}
const show = (id, ...nodes) => $(id).replaceChildren(...nodes.flat(Infinity).filter((n) => n != null && n !== false && n !== ""));

const state = { ride: { from: null, to: null }, train: null, stations: {}, meta: null, punct: null, recent: null, tables: {}, days: [], day: null, feed: null, feedAt: 0, alerts: null, alertsAt: 0, timer: null };
const name = (uic) => state.stations[uic]?.[0] ?? `Gare ${uic}`;
const today = () => ymd(nowS());

// ---- data ----------------------------------------------------------------------------------

/** Runs of the train on day `d` (null: timetable not published). */
function runsFor(d) {
  state.tables[d] ??= json(`geo/timetable-${d}.json`).then((tt) => (tt ? runsOf(tt, state.train) : null));
  return state.tables[d];
}

async function loadFeed() {
  if (state.feed && nowS() - state.feedAt < LIVE_EVERY - 10) return state.feed;
  const res = await fetch(FEED_URL, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  state.feed = decodeFeed(await res.arrayBuffer());
  state.feedAt = nowS();
  prepare(state.feed);
  return state.feed;
}

async function loadAlerts() {
  if (state.alerts && nowS() - state.alertsAt < 180) return state.alerts;
  const res = await fetch(ALERTS_URL, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  state.alerts = indexAlerts(decodeFeed(await res.arrayBuffer()));
  state.alertsAt = nowS();
  return state.alerts;
}

/** Is the run within the window of the live feed (an hour ahead, passed stops kept a while)? */
function liveWindow(run) {
  if (run.day !== today()) return false;
  const midnight = parisMidnight(run.day);
  const now = nowS();
  return now >= midnight + 60 * (depOf(run.stops[0]) - 90) && now <= midnight + 60 * (arrOf(run.stops.at(-1)) + 120);
}

function feedRun(run) {
  if (!state.feed) return null;
  const last = run.stops.at(-1);
  return liveRun(state.feed, run.train, last.uic, parisMidnight(run.day) + 60 * arrOf(last), nowS())?.run ?? null;
}

// ---- rendering -----------------------------------------------------------------------------

function bar(d) {
  const s = shares(d);
  const parts = [["p-ok", s.onTime], ["p-5", s.late5], ["p-15", s.late15], ["p-x", s.cancelled]];
  return el("div", { class: "pbar" }, parts.map(([cls, x]) => (x >= 0.005 ? el("span", { class: `pseg ${cls}`, style: `width:${(100 * x).toFixed(1)}%` }) : "")));
}

function legend() {
  return el("div", { class: "plegend small muted" }, CLASSES.map(([k, label]) => el("span", {}, el("span", { class: `pdot p-${k}` }), label)));
}

function alertBox(a) {
  const sev = a.kind === "suppression" ? "sev-high" : a.severe ? "sev-mid" : "sev-low";
  const text = a.text.length > 260 ? `${a.text.slice(0, 257).trimEnd()}…` : a.text;
  return el("div", { class: `alert ${sev}`, title: a.text.length > 260 ? a.text : null },
    el("strong", {}, `⚠ Alerte SNCF · ${a.label}`), text ? el("div", {}, text) : "");
}

const delayWord = (d) => (d >= 1 ? `+${Math.round(d)} min` : "à l'heure");

function liveLine(sum) {
  if (!sum) return "";
  if (sum.kind === "cancelled") return el("p", { class: "high" }, el("strong", {}, "En direct : supprimé"), " (flux temps réel SNCF).");
  const cls = sum.delay >= 15 ? "high" : sum.delay >= 5 ? "mid" : "low";
  const where = sum.kind === "arrived" ? `arrivé à ${name(sum.uic)}` : sum.first ? `au départ de ${name(sum.uic)}` : `prochain arrêt ${name(sum.uic)}`;
  return el("p", {}, el("strong", { class: cls }, `En direct : ${delayWord(sum.delay)}`), ` · ${where} (mis à jour à ${new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" }).format(new Date(state.feed.timestamp * 1000))}).`);
}

function stopRow(run, s, i, live) {
  const last = i === run.stops.length - 1;
  const ls = live?.get(s.uic);
  const t = i === 0 ? depOf(s) : arrOf(s);
  const dep = !last && i > 0 && s.dep >= 0 && s.arr >= 0 && s.dep !== s.arr ? el("span", { class: "muted" }, `dép. ${minText(s.dep)}`) : "";
  const liveTag = ls?.skipped ? el("span", { class: "high" }, "supprimé") : ls?.delay >= 1 ? el("span", { class: ls.delay >= 15 ? "high" : "mid" }, `+${Math.round(ls.delay)} min`) : "";
  let punct = el("div", { class: "s-punct" }, "départ");
  if (i > 0) {
    const d = state.meta && lookup(state.meta, { [shardOf(state.meta, run.train)]: state.punct }, run.train, s.uic, run.category);
    punct = d
      ? el("div", { class: "s-punct", "data-tip": punctSentence(d, name(s.uic)) }, bar(d), punctLine(d), d.from === "category" ? " (moyenne de la catégorie)" : "")
      : "";
  }
  const mine = s.uic === state.ride.from || s.uic === state.ride.to;
  return el("li", { class: `stop${ls?.skipped ? " skipped" : ""}${mine ? " mine" : ""}` },
    el("div", { class: "s-time" }, minText(t), dep, liveTag),
    el("div", { class: "s-rail" }),
    el("div", { class: "s-body" }, el("div", { class: "s-name" }, name(s.uic)), punct));
}

function runCard(run) {
  const first = run.stops[0];
  const last = run.stops.at(-1);
  const fr = feedRun(run);
  const live = fr ? liveStops(fr) : null;
  const alerts = tripAlerts(state.alerts, run);
  return el("article", { class: "card" },
    el("div", { class: "rhead" },
      el("h2", {}, `${name(first.uic)} → ${name(last.uic)}`),
      el("span", { class: "muted small" }, `${minText(depOf(first))} → ${minText(arrOf(last))} · ${duration(arrOf(last) - depOf(first))} · ${run.stops.length} gares`)),
    liveLine(fr ? liveSummary(fr, nowS()) : null),
    alerts.map(alertBox),
    el("ol", { class: "stops" }, run.stops.map((s, i) => stopRow(run, s, i, live))),
    el("p", { class: "muted small" }, "Sous chaque gare : sa ponctualité à l'arrivée ces 4 dernières semaines («\u00a015 min+\u00a0» : 15 min de retard ou plus, ou supprimé)."),
    legend(),
    calendarBox(run));
}

const tag = (run) => `${SHORT[run.category] ?? run.category} ${run.train}`;

/** Add the ride to a calendar, from the boarding to the alighting station chosen (preset by the
 *  journey that linked here): .ics file with an alarm, or Google Calendar. */
function calendarBox(run) {
  const n = run.stops.length;
  const at = (uic, otherwise) => {
    const k = run.stops.findIndex((s) => s.uic === uic);
    return k >= 0 ? k : otherwise;
  };
  let from = Math.min(at(state.ride.from, 0), n - 2);
  let to = at(state.ride.to, n - 1);
  if (to <= from) to = n - 1;
  const option = (k, sel, time) => el("option", { value: String(k), selected: k === sel }, `${name(run.stops[k].uic)} · ${minText(time(run.stops[k]))}`);
  const pick = (key) => (e) => {
    state.ride[key] = run.stops[Number(e.target.value)].uic;
    if (key === "from" && at(state.ride.to, n - 1) <= Number(e.target.value)) state.ride.to = run.stops[n - 1].uic;
    selectDay(state.day);
  };
  const event = () => ({ ...rideEvent(run, from, to, parisMidnight(run.day), { name, tag, base: location.origin }), alarmMin: ALARM_MIN });
  return el("div", { class: "cal" },
    el("h3", {}, "Ajouter à mon agenda"),
    el("div", { class: "cal-row" },
      el("label", {}, "Montée", el("select", { onchange: pick("from") }, run.stops.slice(0, n - 1).map((_, k) => option(k, from, depOf)))),
      el("label", {}, "Descente", el("select", { onchange: pick("to") }, run.stops.map((_, k) => (k > from ? option(k, to, arrOf) : null))))),
    el("div", { class: "cal-row" },
      el("button", { type: "button", class: "chip", onclick: () => saveIcs(calendar([event()], nowS()), `train-${run.train}-${run.day}.ics`) }, "📅 Fichier agenda (.ics)"),
      el("button", { type: "button", class: "chip", onclick: () => window.open(googleLink(event()), "_blank", "noopener") }, "Google Agenda")),
    el("p", { class: "muted small" }, `Avec le lien vers cette page et un rappel ${ALARM_MIN} min avant le départ (.ics).`));
}

const tomorrow = () => nextDays(today(), 1)[0];
const dayLabel = (d) => (d === today() ? "Aujourd'hui" : d === tomorrow() ? "Demain" : dayText(d));
const dayWords = (d) => (d === today() ? "aujourd'hui" : d === tomorrow() ? "demain" : `le ${dayText(d)}`);

function header(run) {
  const cat = SHORT[run.category] ?? run.category;
  const route = `${name(run.stops[0].uic)} → ${name(run.stops.at(-1).uic)}`;
  $("title").textContent = `${cat} ${run.train}`;
  $("subtitle").textContent = `${route} · horaires, retards en direct et ponctualité gare par gare.`;
  document.title = `${cat} ${run.train} ${route} : retards et ponctualité · Train & Correspondances`;
}

async function selectDay(d) {
  state.day = d;
  for (const b of $("days").children) b.setAttribute("aria-pressed", String(b.dataset.day === d));
  const runs = await runsFor(d);
  if (state.day !== d) return;
  if (runs === null) return show("runs", el("p", { class: "card muted" }, `Horaires du ${dayText(d)} pas encore publiés.`));
  if (!runs.length) return show("runs", el("p", { class: "card muted" }, `Le train ${state.train} ne circule pas ${dayWords(d)} (horaires publiés).`));
  header(runs[0]);
  show("runs", runs.map(runCard));
  const later = [];
  if (runs.some(liveWindow)) later.push(loadFeed());
  if (d === today() || d === tomorrow()) later.push(loadAlerts());
  if (!later.length) return;
  await Promise.allSettled(later);
  if (state.day === d) show("runs", runs.map(runCard));
}

function renderDays() {
  show("days", state.days.map((d) => el("button", { type: "button", "data-day": d, "aria-pressed": "false", onclick: () => selectDay(d) }, dayLabel(d))));
  $("days").hidden = false;
}

function renderRecent() {
  const days = recentOf(state.meta, state.recent, state.train);
  if (!days) return;
  const detail = el("p", { class: "small", id: "day-detail" }, "Touchez un jour pour le détail.");
  const square = ({ date, v }) => {
    const text = `${dayText(date)} : ${dayOutcome(v)}`;
    return el("span", { class: `day p-${dayClass(v) ?? "none"}`, tabindex: "0", role: "img", "aria-label": text, "data-tip": text,
      onclick: () => { detail.textContent = text; }, onfocus: () => { detail.textContent = text; } });
  };
  show("recent", el("section", { class: "card" },
    el("h2", {}, "Ces 4 dernières semaines, jour par jour"),
    el("p", { class: "muted small" }, `Retard à l'arrivée au terminus · ${dayText(days[0].date)} → ${dayText(days.at(-1).date)}`),
    el("div", { class: "days" }, days.map(square)),
    detail,
    el("div", { class: "plegend small muted" }, [...CLASSES, ["none", "pas vu"]].map(([k, label]) => el("span", {}, el("span", { class: `pdot p-${k}` }), label))),
    el("p", { class: "small", style: "margin-top:8px" }, recentSentence(days))));
}

async function init() {
  startAnalytics();
  $("find").addEventListener("submit", (e) => {
    e.preventDefault();
    const n = trainNumberOf($("n").value);
    if (n) location.search = `?n=${n}`;
    else $("status").textContent = "Entrez le numéro du train : des chiffres, par exemple 6611.";
  });
  const params = new URLSearchParams(location.search);
  const n = trainNumberOf(params.get("n"));
  state.ride = { from: params.get("de"), to: params.get("a") };
  if (!n) return $("n").focus();
  state.train = n;
  $("n").value = n;
  $("title").textContent = `Train ${n}`;
  $("status").textContent = "Chargement…";
  const [stations, meta] = await Promise.all([json("geo/stations.json"), json("model/punctuality.json")]);
  state.stations = stations ?? {};
  state.meta = meta;
  if (meta) {
    const k = shardOf(meta, n);
    [state.punct, state.recent] = await Promise.all([json(`model/punctuality/${k}.json`), meta.recent ? json(`model/recent/${k}.json`) : null]);
  }
  state.days = [today(), ...nextDays(today())];
  let first = null;
  const asked = params.get("j"); // the day of the journey that linked here
  const order = state.days.includes(asked) ? [asked, ...state.days.filter((d) => d !== asked)] : state.days;
  for (const d of order) {
    const runs = await runsFor(d);
    if (runs?.length) { first = d; break; }
  }
  const known = first || state.recent?.[n] || state.punct?.[n];
  $("status").textContent = known ? "" : `Aucun train n° ${n} dans les horaires d'aujourd'hui et des 2 jours suivants, ni ces 4 dernières semaines. Vérifiez le numéro sur votre billet.`;
  if (!known) return;
  renderRecent();
  if (!first) {
    $("subtitle").textContent = "Ne circule pas aujourd'hui ni les 2 jours suivants (horaires publiés).";
    return;
  }
  renderDays();
  await selectDay(first);
  // live delays move: redraw the selected day while the page stays open
  state.timer = setInterval(() => { if (!document.hidden) selectDay(state.day); }, LIVE_EVERY * 1000);
}

init();
