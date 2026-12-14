// Page per train (train.html?n=6703): its runs today and the next 2 days with live delays, SNCF
// alerts and its punctuality at each station, then how it ended each of the last archived days.
import { indexAlerts, tripAlerts } from "./alerts.mjs";
import { startAnalytics } from "./analytics.mjs";
import { ALARM_MIN, calendar, googleLink, rideEvent, saveIcs } from "./ics.mjs";
import { ALERTS_URL, decodeFeed, FEED_URL, prepare } from "./core.mjs";
import { dotKey, dots, el, icon, show } from "./dom.mjs";
import { liveRun, parisMidnight } from "./plan.mjs";
import { lookup, punctLine, punctSentence, shardOf, tenths } from "./punctuality.mjs";
import { arrOf, dayClass, dayOutcome, dayText, depOf, liveStops, liveSummary, nextDays, recentOf, recentSentence, runsOf, trainNumberOf } from "./train.mjs";

const $ = (id) => document.getElementById(id);
const nowS = () => Date.now() / 1000;
const ymd = (epoch) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(epoch * 1000)).replaceAll("-", "");
const minText = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}${m >= 1440 ? " (J+1)" : ""}`;
const duration = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);
const json = (url) => fetch(url).then((r) => (r.ok ? r.json() : null), () => null);
const SHORT = { "Train TER": "TER", "TGV INOUI": "TGV", INTERCITES: "Intercités", "INTERCITES de nuit": "Intercités de nuit" };
const LIVE_EVERY = 120; // seconds between two reads of the live feed
const tone = (delay) => (delay >= 15 ? "bad" : delay >= 5 ? "late" : "ok");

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

function alertBox(a) {
  const sev = a.kind === "suppression" ? "sev-high" : a.severe ? "sev-mid" : "sev-low";
  const long = a.text.length > 260;
  const body = el("div", {}, long ? `${a.text.slice(0, 240).trimEnd()}… ` : a.text);
  if (long) body.append(el("button", { type: "button", class: "btn link", onclick: () => body.replaceChildren(a.text) }, "Lire la suite"));
  return el("div", { class: `alert ${sev}` }, el("strong", {}, icon("alert"), `Alerte SNCF : ${a.label}`), a.text ? body : "");
}

const clock = () => new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" }).format(new Date(state.feed.timestamp * 1000));

/** Where the train is now, from the live feed: a banner above its stops. */
function liveLine(sum) {
  if (!sum) return "";
  if (sum.kind === "cancelled") return el("p", { class: "banner live-banner bad" }, icon("live"), el("strong", {}, "En direct : supprimé"), " (annonce SNCF).");
  const late = sum.delay >= 1 ? `${Math.round(sum.delay)} min de retard` : "à l'heure";
  const where = sum.kind === "arrived" ? `Arrivé à ${name(sum.uic)}` : sum.first ? `Au départ de ${name(sum.uic)}` : `Prochain arrêt : ${name(sum.uic)}`;
  return el("p", { class: `banner live-banner ${tone(sum.delay)}` }, icon("live"), el("strong", {}, `En direct : ${late}.`), el("span", {}, `${where}. Mis à jour à ${clock()}.`));
}

function stopRow(run, s, i, live) {
  const last = i === run.stops.length - 1;
  const ls = live?.get(s.uic);
  const t = i === 0 ? depOf(s) : arrOf(s);
  const dep = !last && i > 0 && s.dep >= 0 && s.arr >= 0 && s.dep !== s.arr ? el("span", { class: "muted" }, `dép. ${minText(s.dep)}`) : "";
  const liveTag = ls?.skipped ? el("span", { class: "bad" }, "supprimé") : ls?.delay >= 1 ? el("span", { class: tone(ls.delay) }, `+${Math.round(ls.delay)} min`) : "";
  let punct = el("div", { class: "s-punct" }, "départ");
  if (i > 0) {
    const d = state.meta && lookup(state.meta, { [shardOf(state.meta, run.train)]: state.punct }, run.train, s.uic, run.category);
    punct = d
      ? el("div", { class: "s-punct" }, dots(tenths(d), punctSentence(d, name(s.uic))), el("span", {}, punctLine(d), d.from === "category" ? " (moyenne des trains du même type)" : ""))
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
    el("div", { class: "run-head" },
      el("h2", {}, name(first.uic), el("span", { class: "arrow" }, " → "), name(last.uic)),
      el("span", { class: "mono" }, `${minText(depOf(first))} → ${minText(arrOf(last))} · ${duration(arrOf(last) - depOf(first))}`)),
    liveLine(fr ? liveSummary(fr, nowS()) : null),
    alerts.map(alertBox),
    el("p", { class: "note" }, `${run.stops.length} gares. Sous chacune : comment ce train y est arrivé, sur 10 arrivées ces 4 dernières semaines.`),
    dotKey(),
    el("ol", { class: "stops" }, run.stops.map((s, i) => stopRow(run, s, i, live))),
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
    el("h3", {}, "Ajouter à l'agenda"),
    el("div", { class: "cal-row" },
      el("label", {}, "Je monte à", el("select", { onchange: pick("from") }, run.stops.slice(0, n - 1).map((_, k) => option(k, from, depOf)))),
      el("label", {}, "Je descends à", el("select", { onchange: pick("to") }, run.stops.map((_, k) => (k > from ? option(k, to, arrOf) : null))))),
    el("div", { class: "actions" },
      el("button", { type: "button", class: "btn small", onclick: () => saveIcs(calendar([event()], nowS()), `train-${run.train}-${run.day}.ics`) }, icon("calendar"), "Ajouter à l'agenda"),
      el("button", { type: "button", class: "btn small", onclick: () => window.open(googleLink(event()), "_blank", "noopener") }, icon("external"), "Google Agenda")),
    el("p", { class: "note" }, `Avec un rappel ${ALARM_MIN} min avant le départ et le lien vers cette page.`));
}

const tomorrow = () => nextDays(today(), 1)[0];
const dayLabel = (d) => (d === today() ? "Aujourd'hui" : d === tomorrow() ? "Demain" : dayText(d));
const dayWords = (d) => (d === today() ? "aujourd'hui" : d === tomorrow() ? "demain" : `le ${dayText(d)}`);

function header(run) {
  const cat = SHORT[run.category] ?? run.category;
  const route = `${name(run.stops[0].uic)} → ${name(run.stops.at(-1).uic)}`;
  $("title").textContent = `${cat} ${run.train}`;
  $("subtitle").textContent = `${route}. Ses arrêts, son retard en direct et sa ponctualité à chaque gare.`;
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

/** The archived days as a calendar (weeks in rows, Monday first), one mark per day. */
function renderRecent() {
  const days = recentOf(state.meta, state.recent, state.train);
  if (!days) return;
  const detail = el("p", { class: "day-detail" }, "Touchez un jour pour le détail.");
  const mark = ({ date, v }) => {
    const text = `${dayText(date)} : ${dayOutcome(v)}`;
    return el("span", { class: `d d-${dayClass(v) ?? "none"}`, tabindex: "0", role: "img", "aria-label": text, title: text,
      onclick: () => { detail.textContent = text; }, onfocus: () => { detail.textContent = text; } });
  };
  const lead = (new Date(`${days[0].date}T12:00:00Z`).getUTCDay() + 6) % 7; // empty cells before the first day
  show("recent", el("section", { class: "card" },
    el("h2", {}, "Ces 4 dernières semaines, jour par jour"),
    el("p", { class: "note" }, `Son retard à l'arrivée au terminus (du ${dayText(days[0].date)} au ${dayText(days.at(-1).date)})`),
    el("div", { class: "days" }, ["L", "M", "M", "J", "V", "S", "D"].map((w) => el("span", { class: "wd", "aria-hidden": "true" }, w)),
      Array.from({ length: lead }, () => el("span", {})), days.map(mark)),
    detail,
    dotKey([["none", "pas vu"]]),
    el("p", { class: "recent-sum" }, recentSentence(days))));
}

/** "Où le trouver ?": the guide under the number field, opened on demand (and when the number
 *  is missing or unknown). */
function showHelp(open) {
  $("n-help").hidden = !open;
  $("n-help-toggle").setAttribute("aria-expanded", String(open));
}

async function init() {
  startAnalytics();
  $("n-help-toggle").addEventListener("click", () => showHelp($("n-help").hidden));
  $("find").addEventListener("submit", (e) => {
    e.preventDefault();
    const n = trainNumberOf($("n").value);
    if (n) location.search = `?n=${n}`;
    else {
      $("status").textContent = /\d{7}/.test($("n").value)
        ? "Ce numéro est trop long : c'est sans doute le numéro d'e-billet. Le numéro du train a 4 à 6 chiffres."
        : "Entrez le numéro du train : des chiffres, par exemple 6703.";
      showHelp(true);
    }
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
    if (runs?.length) {
      first = d;
      break;
    }
  }
  const known = first || state.recent?.[n] || state.punct?.[n];
  $("status").textContent = known ? "" : `Aucun train n° ${n} dans les horaires d'aujourd'hui et des 2 jours suivants, ni ces 4 dernières semaines. Vérifiez le numéro sur votre billet.`;
  if (!known) return showHelp(true);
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
