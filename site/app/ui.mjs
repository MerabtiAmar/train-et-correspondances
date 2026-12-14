import { indexAlerts, tripAlerts } from "./alerts.mjs";
import { startAnalytics } from "./analytics.mjs";
import { ALERTS_URL, arrivalsAt, busiestStations, connections, decodeFeed, FEED_URL, prepare, runState } from "./core.mjs";
import { dotKey, dots, el, icon, show } from "./dom.mjs";
import { calendar, googleLink, journeyEvents, journeySummary, saveIcs, trainPage } from "./ics.mjs";
import { accessLinks, assess, combineTimetables, expectedLoss, liveRun, loadTimetable, missedPlan, nearestStation, plan, reliabilityLabel, riskWords, searchStations, stationIndex, stationTransfers, uicsOf, withLinks } from "./plan.mjs";
import { freq, lookup, punctBasis, punctLine, punctSentence, shardOf, tenths } from "./punctuality.mjs";

// Search page (index.html). Words and look: docs/DESIGN.md.

const $ = (id) => document.getElementById(id);
const nowS = () => Date.now() / 1000;
const ymd = (epoch) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(epoch * 1000)).replaceAll("-", "");
const hhmmFmt = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" });
const clock = (epoch) => hhmmFmt.format(new Date(epoch * 1000));
const minText = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}${m >= 1440 ? " (J+1)" : ""}`;
const duration = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);
const lateText = (d) => (d >= 1 ? `${Math.round(d)} min de retard` : "à l'heure");
const upper = (s) => s.charAt(0).toUpperCase() + s.slice(1);

const state = { spec: null, rates: null, stations: {}, areas: {}, access: {}, tables: {}, index: null, feed: null, feedAt: 0, alerts: null, alertsAt: 0, punct: { meta: null, shards: {} }, from: null, to: null, when: "now", journeys: [] };

const stationName = (uic) => state.stations[uic]?.[0] ?? state.areas[uic]?.[1] ?? `Gare ${uic}`;
// a searched place in a field: "Paris (toutes les gares)" for a city, else the station
const fieldText = (s) => (s ? (s.city ? `${s.name} (toutes les gares)` : s.name) : "");

// ---- data ----------------------------------------------------------------------------------

// Station names and positions: fetched once, needed before any timetable (station changes).
const stationsData = () => (state.stationsP ??= fetch("geo/stations.json").then((r) => r.json()));

async function timetableFor(day) {
  if (!state.tables[day]) {
    const [res, stations, idf] = await Promise.all([
      fetch(`geo/timetable-${day}.json`),
      stationsData(),
      // Île-de-France crossing times (optional: a rough rule is used without them)
      fetch(`geo/idf-${day}.json`).then((r) => (r.ok ? r.json() : null), () => null),
    ]);
    if (!res.ok) throw new Error(`horaires du ${day.slice(6)}/${day.slice(4, 6)} pas encore publiés`);
    state.tables[day] = loadTimetable(await res.json(), stationTransfers(stations, idf));
  }
  return state.tables[day];
}

/** Times between Île-de-France stations without SNCF train and the main SNCF stations (lazy:
 *  only needed when one of them is searched). */
async function accessFor(day) {
  if (!(day in state.access)) {
    const res = await fetch(`geo/idf-access-${day}.json`);
    state.access[day] = res.ok ? await res.json() : null;
  }
  return state.access[day];
}

/** The day's timetable, plus the next day's for evening searches (journeys past midnight). */
async function timetableFrom(day, afterMin) {
  const tl = await timetableFor(day);
  if (afterMin < 16 * 60) return tl;
  const key = `${day}+`;
  if (!state.tables[key]) {
    const next = ymd(tl.midnight + 36 * 3600);
    state.tables[key] = await timetableFor(next).then((n) => combineTimetables(tl, n), () => tl);
  }
  return state.tables[key];
}

/** SNCF service alerts of the day, indexed by train and day (alerts.mjs), refreshed every 3 min. */
async function loadAlerts() {
  if (state.alerts && nowS() - state.alertsAt < 180) return state.alerts;
  const res = await fetch(ALERTS_URL, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  state.alerts = indexAlerts(decodeFeed(await res.arrayBuffer()));
  state.alertsAt = nowS();
  return state.alerts;
}

/** Punctuality of the trains of `list` (punctuality.mjs): the meta file once, then the shards of
 *  their train numbers. Resolves true when something new arrived (the results are redrawn). */
const punctMeta = () => (state.punctMetaP ??= fetch("model/punctuality.json").then((r) => (r.ok ? r.json() : null), () => null));

async function loadPunctuality(list) {
  const meta = await punctMeta();
  if (!meta) return false;
  const fresh = !state.punct.meta;
  state.punct.meta = meta;
  const need = [...new Set(list.flatMap((j) => j.legs.map((l) => shardOf(meta, l.trip.train))))].filter((k) => !(k in state.punct.shards));
  await Promise.all(need.map((k) => fetch(`model/punctuality/${k}.json`)
    .then((r) => (r.ok ? r.json() : {}), () => ({}))
    .then((d) => { state.punct.shards[k] = d; })));
  return fresh || need.length > 0;
}

/** Punctuality of a ride at the station where the traveller gets off (null: not loaded yet). */
function punctOf(leg) {
  const { meta, shards } = state.punct;
  return lookup(meta, shards, leg.trip.train, leg.trip.stops[leg.to].uic, leg.trip.category);
}

async function loadFeed() {
  if (state.feed && nowS() - state.feedAt < 90) return state.feed;
  const res = await fetch(FEED_URL, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  state.feed = decodeFeed(await res.arrayBuffer());
  state.feedAt = nowS();
  prepare(state.feed);
  show("live-status", `Retards en direct à jour (${clock(state.feed.timestamp)}).`);
  return state.feed;
}

// ---- station fields with suggestions -------------------------------------------------------

function stationField(key) {
  const input = $(key);
  const list = $(`${key}-list`);
  let options = [];
  let active = -1;
  const pick = (s) => {
    state[key] = s;
    input.value = fieldText(s);
    list.hidden = true;
    if (key === "from" && !state.to) $("to").focus();
  };
  const render = () => {
    // a city first: the site then picks its station that suits the journey
    list.replaceChildren(...options.map((s, i) =>
      el("li", { role: "option", class: `${i === active ? "active" : ""}${s.city ? " city" : ""}`, "aria-selected": i === active, onmousedown: (e) => { e.preventDefault(); pick(s); } },
        s.city ? el("span", {}, el("strong", {}, s.name), " · toutes les gares") : el("span", {}, s.name),
        el("span", { class: "muted small" }, s.city ? `${s.uics.length} gares` : s.idf ? s.lines : `${s.weight} trains/jour`))));
    list.hidden = !options.length;
  };
  input.addEventListener("input", () => {
    state[key] = null;
    options = state.index ? searchStations(state.index, input.value, 8) : [];
    active = options.length ? 0 : -1;
    render();
  });
  input.addEventListener("keydown", (e) => {
    if (list.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      active = (active + (e.key === "ArrowDown" ? 1 : options.length - 1)) % options.length;
      render();
      e.preventDefault();
    } else if (e.key === "Enter" && active >= 0) {
      pick(options[active]);
      e.preventDefault();
    } else if (e.key === "Escape") list.hidden = true;
  });
  input.addEventListener("blur", () => {
    if (!state[key] && options.length) pick(options[0]); // forgiving: keep the best match
    list.hidden = true;
  });
}

function setStation(key, s) {
  state[key] = s;
  $(key).value = fieldText(s);
}

// ---- search --------------------------------------------------------------------------------

function requestedStart() {
  const now = nowS();
  if (state.when === "now") return { day: ymd(now), afterMin: null, now, label: "au départ maintenant" };
  const time = $("time").value || "08:00";
  const [h, m] = time.split(":").map(Number);
  const day = ymd(now + (state.when === "tomorrow" ? 86400 : 0));
  return { day, afterMin: h * 60 + m, now, label: `${state.when === "tomorrow" ? "demain" : "aujourd'hui"} à partir de ${time.replace(":", " h ")}` };
}

const notice = (text) => show("results", el("p", { class: "banner" }, text));

async function search(ev) {
  ev?.preventDefault();
  if (!state.from || !state.to) return notice("Choisissez une ville ou une gare de départ et d'arrivée dans la liste proposée.");
  const [from, to] = [uicsOf(state.from), uicsOf(state.to)];
  if (from.some((u) => to.includes(u))) {
    return notice(state.from.city || state.to.city ? "Le départ et l'arrivée sont dans la même ville : choisissez une gare précise dans la liste." : "Le départ et l'arrivée sont la même gare.");
  }
  if (state.from.idf && state.to.idf) {
    return notice("Ces deux gares ne sont desservies que par le métro, le RER, le Transilien ou le tram. Ce site calcule les trajets en train SNCF : pour ce trajet, consultez Île-de-France Mobilités.");
  }
  remember(state.from, state.to);
  queue.length = 0; // plan B searches of the previous results are no longer needed
  show("results", el("p", { class: "status-line" }, "Recherche des trajets…"));
  try {
    const { day, afterMin, now, label } = requestedStart();
    const base = await timetableFor(day);
    const after = afterMin ?? Math.floor((now - base.midnight) / 60) - 2;
    let tl = await timetableFrom(day, after);
    if (state.from.idf || state.to.idf) {
      const access = await accessFor(day);
      if (!access) throw new Error("temps de trajet en Île-de-France pas encore publiés pour ce jour");
      tl = withLinks(tl, accessLinks(access, [state.from.uic, state.to.uic]));
    }
    const journeys = plan(tl, from, to, after, 6);
    state.journeys = { tl, list: journeys, label, from: state.from, to: state.to };
    renderJourneys();
    loadFeed().then(renderJourneys).catch(() => show("live-status", "Retards en direct indisponibles : horaires prévus seulement."));
    loadAlerts().then(renderJourneys).catch(() => {}); // alerts are a plus: the page works without them
    loadPunctuality(journeys).then((fresh) => fresh && renderJourneys()).catch(() => {});
  } catch (e) {
    notice(`Impossible de chercher : ${e.message}.`);
  }
}

function renderJourneys() {
  const { tl, list, label, from, to } = state.journeys;
  const title = el("h2", {}, from.name, el("span", { class: "arrow" }, " → "), to.name);
  if (!list.length) {
    return show("results", el("div", { class: "results-head" }, el("div", {}, title)),
      el("p", { class: "banner" }, "Aucun trajet au départ dans les 4 heures qui suivent. Essayez un autre moment de la journée."));
  }
  const ctx = { feed: state.feed, spec: state.spec, rates: state.rates, plan: state.plan, alerts: state.alerts, timetable: tl };
  const now = nowS();
  const assessed = list.map((j) => assess(ctx, j, now));
  show("results",
    el("div", { class: "results-head" },
      el("div", {}, title, el("p", { class: "note" }, `${list.length} trajet${list.length > 1 ? "s" : ""} ${label}. Touchez un trajet pour le détail.`)),
      el("button", { type: "button", class: "btn small", onclick: () => $("help").showModal() }, icon("help"), "Comment lire ?")),
    el("ul", { class: "journeys" }, assessed.map((j, i) => journeyCard(j, assessed.slice(i + 1), tl, now))));
}

const SHORT = { "Train TER": "TER", "TGV INOUI": "TGV", INTERCITES: "Intercités", "INTERCITES de nuit": "Intercités de nuit" };
const trainTag = (trip) => `${SHORT[trip.category] ?? trip.category} ${trip.train}`;

/** "TER 17613" as a tag: brand in the text face, number in the mono face. */
function trainBadge(trip, attrs = {}) {
  return el(attrs.href ? "a" : "span", { class: "train-tag", ...attrs }, SHORT[trip.category] ?? trip.category, el("span", { class: "mono" }, trip.train));
}

function liveDelay(trip, k0, tl, now) {
  const s = trip.stops[k0];
  const found = liveRun(state.feed, trip.train, s.uic, tl.midnight + 60 * (s.dep >= 0 ? s.dep : s.arr), now);
  if (!found) return null;
  const { run, k } = found;
  if (run.cancelled) return { cancelled: true };
  const st = runState(run.stops, k + 1, null, now);
  return st.hasKnown ? { delay: st.knownDelay } : null;
}

/** What the live feed says of the first train now (nothing when it is on time). */
function liveChip(live) {
  if (live?.cancelled) return el("span", { class: "live bad" }, icon("live"), "Supprimé aujourd'hui");
  if (live?.delay >= 1) return el("span", { class: "live late" }, icon("live"), `En direct : ${lateText(live.delay)}`);
  return "";
}

// "en métro 4 puis RER B" -> "Métro 4 puis RER B"; "à pied" -> "À pied"
const modeTitle = (mode) => upper(mode.replace(/^en /, ""));

// ---- if a connection is missed: plan B searches in the background ------------------------

const missed = new WeakMap(); // journey legs -> { plans, done, waiting }: kept across re-renders
const queue = []; // one plan B search per task, between frames so the page stays responsive
let pumping = false;

function pump() {
  if (pumping) return;
  pumping = true;
  const step = () => {
    const task = queue.shift();
    if (!task) {
      pumping = false;
      return;
    }
    task();
    setTimeout(step, 0);
  };
  setTimeout(step, 0);
}

/** Calls `done(plans)` with the plan B of each connection of `j` (searched once, in order). */
function withMissed(j, tl, done) {
  let m = missed.get(j.legs);
  if (!m) {
    m = { plans: [], done: false, waiting: [] };
    missed.set(j.legs, m);
    const to = uicsOf(state.journeys.to); // a city: any of its stations will do
    j.connections.forEach((_, i) => queue.push(() => {
      m.plans[i] = missedPlan(tl, j, i, to);
      if (i === j.connections.length - 1) {
        m.done = true;
        m.waiting.splice(0).forEach((f) => f(m.plans));
      }
    }));
    pump();
  }
  if (m.done) done(m.plans);
  else m.waiting.push(done);
}

const lossText = (minutes, atLeast) => (minutes < 1 ? "moins d'1 min" : `${atLeast ? "au moins " : "environ "}${duration(Math.round(minutes))}`);

// ---- one journey: the card -----------------------------------------------------------------

/** The risk of the whole journey in words, under its times. */
function journeyRisk(j) {
  const p = 1 - j.reliability;
  if (j.connections.length === 1) return `Correspondance ${riskWords(p)}`;
  if (p < 0.02) return "Correspondances très rarement ratées";
  return `Au moins une correspondance ${riskWords(p)}`;
}

/** Status badge: a shape (disc, ring, square) and a word, never the colour alone. */
function verdict(label, tone) {
  return el("span", { class: `badge ${tone}` }, tone === "neutral" ? "" : el("span", { class: `d d-${tone}` }), label);
}

function journeyCard(j, later, tl, now) {
  const across = j.crossing; // no train: metro / RER / on foot only
  const direct = j.legs.length === 1;
  const oneTrain = direct && (j.startWalk || j.endWalk); // metro / RER before or after the train
  const alerts = j.legs.flatMap((l) => tripAlerts(state.alerts, l.trip));
  const severe = alerts.filter((a) => a.severe);
  const cancelled = alerts.some((a) => a.kind === "suppression");
  const [label, tone] = across ? ["Sans train", "neutral"]
    : direct && cancelled ? ["Supprimé ?", "bad"]
      : direct ? [oneTrain ? "Un seul train" : "Direct", "neutral"] : reliabilityLabel(j.reliability);
  const first = j.legs[0];
  const live = first ? liveDelay(first.trip, first.from, tl, now) : null;
  const n = j.connections.length;
  const where = (c) => (c.walk ? `${stationName(c.uic)} → ${stationName(c.toUic)}` : stationName(c.uic));
  const meta = [
    duration(j.arr - j.dep),
    across ? "attente comprise" : direct ? "sans correspondance" : n === 1 ? `1 correspondance à ${where(j.connections[0])} (${Math.round(j.connections[0].gap)} min)` : `${n} correspondances : ${j.connections.map(where).join(", ")}`,
    j.startWalk && `départ ${j.startWalk.mode} jusqu'à ${stationName(j.startWalk.to)}`,
    j.endWalk && `fin ${j.endWalk.mode} depuis ${stationName(j.endWalk.from)}`,
  ].filter(Boolean).join(" · ");
  // a city was searched: say which of its stations the journey leaves from / arrives at
  const { from: asked, to: wanted } = state.journeys;
  const last = j.legs[j.legs.length - 1];
  const startUic = across?.from ?? j.startWalk?.from ?? first?.trip.stops[first.from].uic;
  const endUic = across?.to ?? j.endWalk?.to ?? last?.trip.stops[last.to].uic;
  const ends = asked.city || wanted.city
    ? el("span", { class: "j-where" }, stationName(startUic), el("span", { class: "arrow", "aria-label": "jusqu'à" }, " → "), stationName(endUic)) : "";
  const trains = across ? [el("span", { class: "train-tag" }, modeTitle(across.mode))]
    : j.legs.flatMap((l, i) => [i ? el("span", { class: "sep", "aria-label": "puis" }, "›") : "", trainBadge(l.trip)]);
  // the live feed already says "supprimé": no second flag for the same news
  const alert = severe.length && !(cancelled && live?.cancelled)
    ? el("span", { class: `live ${cancelled ? "bad" : "late"}` }, icon("alert"), cancelled ? "Alerte SNCF : train annoncé supprimé" : `Alerte SNCF : ${severe[0].label.toLowerCase()}`) : "";
  const d = direct && !across ? punctOf(first) : null;
  const outlook = across ? el("span", { class: "muted" }, "Pas de prévision de retard pour le métro et le RER.")
    : direct ? (d ? el("span", { class: "j-punct" }, dots(tenths(d), null), upper(punctLine(d))) : "")
      : el("span", { class: "j-risk" }, journeyRisk(j));
  let details = null; // built on first opening: the "if you miss it" searches take some time
  const card = el("li", { class: `journey${cancelled ? " alerted" : ""}` },
    el("button", { type: "button", class: "journey-head", "aria-expanded": "false", onclick: (e) => {
      if (!details) card.append(details = el("div", { class: "details" }, journeyDetails(j, later, tl, now)));
      else details.hidden = !details.hidden;
      e.currentTarget.setAttribute("aria-expanded", String(!details.hidden));
    } },
      el("span", { class: "j-times" }, minText(j.dep), el("span", { class: "arrow", "aria-label": "arrivée" }, "→"), minText(j.arr)),
      el("span", { class: "j-verdict" }, verdict(label, tone)),
      ends,
      el("span", { class: "j-meta" }, meta),
      el("span", { class: "j-trains" }, trains, liveChip(live), alert),
      el("span", { class: "j-foot" }, outlook, el("span", { class: "j-more" }, "Détails", icon("chevron")))));
  return card;
}

// ---- one journey: the details --------------------------------------------------------------

/** "prochain départ à 10:42 (TER 17613), arrivée à 12:39, soit 1 h 00 plus tard." from the
 *  plan B `b` of one connection of `j` (null: nothing within the search window). */
function missedText(j, b) {
  if (!b) return "aucun autre trajet dans les 4 heures suivantes.";
  const first = b.legs[0];
  const leave = first ? first.trip.stops[first.from] : null;
  const how = b.crossing ? `${modeTitle(b.crossing.mode)}, à tout moment`
    : `${trainTag(first.trip)}${b.legs.length > 1 ? `, puis ${b.legs.length - 1} correspondance${b.legs.length > 2 ? "s" : ""}` : ""}`;
  const from = b.startWalk ? ` depuis ${stationName(b.startWalk.to)} (${b.startWalk.mode})` : "";
  const late = b.arr - j.arr;
  return `prochain départ à ${minText(leave ? (leave.dep >= 0 ? leave.dep : leave.arr) : b.dep)}${from} (${how}), arrivée à ${minText(b.arr)}${late > 0 ? `, soit ${duration(late)} plus tard` : ", sans retard"}.`;
}

/** One SNCF alert under the train it concerns: kind, then its text (long texts on demand). */
function alertBox(a) {
  const sev = a.kind === "suppression" ? "sev-high" : a.severe ? "sev-mid" : "sev-low";
  const long = a.text.length > 260;
  const body = el("div", {}, long ? `${a.text.slice(0, 240).trimEnd()}… ` : a.text);
  if (long) body.append(el("button", { type: "button", class: "btn link", onclick: () => body.replaceChildren(a.text) }, "Lire la suite"));
  return el("div", { class: `alert ${sev}` }, el("strong", {}, icon("alert"), `Alerte SNCF : ${a.label}`), a.text ? body : "");
}

/** Under each ride: how this train arrived at the traveller's station these last 4 weeks, as 10
 *  marks (one per arrival out of 10), the same in words, and where the numbers come from. */
function punctBox(leg) {
  const d = punctOf(leg);
  if (!d) return "";
  return el("div", { class: "punct" },
    el("h4", {}, "Ponctualité, ces 4 dernières semaines"),
    dots(tenths(d), null, true),
    el("p", {}, punctSentence(d, stationName(leg.trip.stops[leg.to].uic))),
    dotKey(),
    el("p", { class: "note" }, punctBasis(d)));
}

const planB = (text) => el("p", { class: "planb" }, el("strong", {}, "Si vous la ratez : "), text);

/** Journey details as a rail line: each departure and arrival on its own line (time, stop,
 *  station), the ride between them (train, direction, duration, punctuality), the connection
 *  between two trains, and the metro / RER / walk parts on a dotted line. */
function journeyDetails(j, later, tl, now) {
  const dep = (s) => (s.dep >= 0 ? s.dep : s.arr);
  const arr = (s) => (s.arr >= 0 ? s.arr : s.dep);
  const stop = (kind, minute, uic, note) => el("div", { class: `tl-row tl-${kind}` },
    el("div", { class: "tl-time" }, minText(minute)),
    el("div", { class: "tl-rail" }),
    el("div", { class: "tl-place" }, stationName(uic), note ? el("span", { class: "muted small" }, ` · ${note}`) : ""));
  const walkRow = (w) => el("div", { class: "tl-row tl-change" },
    el("div", { class: "tl-time" }),
    el("div", { class: "tl-rail" }),
    el("div", { class: "tl-body" }, el("strong", {}, modeTitle(w.mode)), ` · environ ${w.min} min, attente comprise`));
  const rows = [];
  if (j.crossing) rows.push(stop("dep", j.dep, j.crossing.from, "départ"), walkRow(j.crossing), stop("arr", j.arr, j.crossing.to, "arrivée"));
  if (j.startWalk) rows.push(stop("dep", j.dep, j.startWalk.from, "départ"), walkRow(j.startWalk));
  const planTexts = []; // filled when the plan B searches are done
  const flags = [];
  j.legs.forEach((leg, i) => {
    const a = leg.trip.stops[leg.from];
    const b = leg.trip.stops[leg.to];
    const terminus = leg.trip.stops[leg.trip.stops.length - 1].uic;
    const live = i === 0 ? liveDelay(leg.trip, leg.from, tl, now) : null;
    rows.push(stop("dep", dep(a), a.uic, i === 0 && !j.startWalk ? "départ" : ""));
    rows.push(el("div", { class: "tl-row tl-ride" },
      el("div", { class: "tl-time" }),
      el("div", { class: "tl-rail" }),
      el("div", { class: "tl-body" },
        trainBadge(leg.trip, { href: trainPage(".", leg.trip, leg.from, leg.to), target: "_blank", rel: "noopener", title: "Arrêts, retards et ponctualité de ce train (nouvel onglet)" }),
        terminus !== b.uic ? ` direction ${stationName(terminus)}` : "", ` · ${duration(arr(b) - dep(a))} `,
        liveChip(live),
        tripAlerts(state.alerts, leg.trip).map(alertBox), punctBox(leg))));
    rows.push(stop("arr", arr(b), b.uic, i === j.legs.length - 1 && !j.endWalk ? "arrivée" : ""));
    const c = j.connections[i];
    if (!c) return;
    const why = c.certain ? c.certain
      : c.source === "live" ? `d'après les retards en direct${c.liveA?.knownDelay >= 1 ? ` (votre train a ${lateText(c.liveA.knownDelay)})` : ""}`
        : c.source === "alert" ? "une alerte SNCF annonce la suppression d'un des deux trains ; dans ce cas, 2 correspondances sur 3 sont ratées"
        : c.source === "model" ? "d'après les correspondances des dernières semaines dans cette gare, avec ces trains, à cette heure"
          : "d'après les correspondances semblables des dernières semaines";
    const [word, tone] = reliabilityLabel(1 - c.risk); // same scale as the journey badge
    rows.push(el("div", { class: "tl-row tl-change" },
      el("div", { class: "tl-time" }),
      el("div", { class: "tl-rail" }),
      el("div", { class: `conn ${tone}` },
        el("div", { class: "conn-head" },
          el("strong", {}, c.walk
            ? `Changement de gare ${c.walk.mode} : environ ${c.walk.min} min, puis ${Math.round(c.gap)} min de marge`
            : `Correspondance : ${Math.round(c.gap)} min pour changer de train`),
          flags[i] = el("span", {})),
        el("p", { class: "verdict" }, verdict(word, tone), ` ${upper(riskWords(c.risk))}`),
        el("p", { class: "why" }, `${upper(why)}.`),
        planB(planTexts[i] = el("span", {}, "recherche du train suivant…")))));
  });
  if (j.endWalk) rows.push(walkRow(j.endWalk), stop("arr", j.arr, j.endWalk.to, "arrivée"));
  const out = [el("div", { class: "tl" }, rows)];
  if (j.crossing || j.startWalk || j.endWalk) {
    out.push(el("p", { class: "note" }, "Temps en métro, en RER ou à pied : d'après les horaires d'Île-de-France Mobilités, marche dans les gares et attente comprises (le pire cas de l'heure)."));
  }
  if (j.connections.length) {
    const loss = el("p", {}, "Temps perdu en moyenne : calcul…");
    out.push(el("div", { class: "sum" },
      j.connections.length > 1 ? el("p", {}, `Toutes les correspondances tiennent ${freq(j.reliability)}.`) : "",
      loss));
    withMissed(j, tl, (plans) => {
      plans.forEach((b, i) => planTexts[i].replaceChildren(missedText(j, b)));
      const { total, parts, atLeast } = expectedLoss(j, plans);
      const order = parts.map((p, i) => [p, i]).sort((a, b) => b[0] - a[0]);
      const [top, second] = order;
      // the connection that costs the most time on average, when it clearly stands out
      if (second && top[0] >= 1 && top[0] >= 1.5 * second[0]) flags[top[1]].replaceChildren(el("span", { class: "flag" }, "À surveiller"));
      const c0 = j.connections[0];
      const why = parts.length === 1
        ? plans[0] ? ` (${riskWords(c0.risk)}, et alors ${duration(Math.max(plans[0].arr - j.arr, 0))} de retard à l'arrivée)` : " (pas de train de secours dans les 4 heures)"
        : top[0] >= 0.6 * total && total >= 1 ? `, surtout à ${stationName(j.connections[top[1]].uic)}` : "";
      loss.textContent = `Temps perdu en moyenne à cause des correspondances : ${lossText(total, atLeast)} par voyage${why}.`;
    });
    out.push(el("p", { class: "note" }, "Billet : avec un ",
      el("a", { href: "https://www.sncf-voyageurs.com/fr/contactez-nous/en-cas-de-retard/billet-direct/", target: "_blank", rel: "noopener" }, "billet unique pour tout le trajet"),
      ", la SNCF vous replace sans frais dans le train suivant si vous ratez une correspondance. Avec des billets séparés, ce n'est pas garanti."));
  }
  if (j.legs.length > 1 && j.reliability < 0.75) {
    const safer = later.find((o) => o.legs.length <= 1 || o.reliability >= 0.9);
    if (safer) out.push(el("p", { class: "tip" }, el("strong", {}, "Plus sûr : "), `le trajet de ${minText(safer.dep)} (arrivée ${minText(safer.arr)}, ${safer.legs.length <= 1 ? "sans correspondance" : reliabilityLabel(safer.reliability)[0].toLowerCase()}).`));
  }
  if (j.legs.length) out.push(calendarRow(j, tl));
  return out;
}

/** Add the journey to a calendar: an .ics file (one event per train, connections and links to
 *  the train pages inside, alarm 30 min before) or a Google Calendar event for the whole trip. */
function calendarRow(j, tl) {
  const opts = { name: stationName, tag: trainTag, base: location.origin };
  const events = () => journeyEvents(j, tl.midnight, opts);
  const first = j.legs[0].trip;
  return el("div", { class: "actions" },
    el("button", { type: "button", class: "btn small", onclick: () => saveIcs(calendar(events(), nowS()), `train-${first.train}-${first.day}.ics`) }, icon("calendar"), "Ajouter à l'agenda"),
    el("button", { type: "button", class: "btn small", onclick: () => window.open(googleLink(journeySummary(events(), j, opts)), "_blank", "noopener") }, icon("external"), "Google Agenda"));
}

// ---- recent trips --------------------------------------------------------------------------

function recent() {
  try {
    return JSON.parse(localStorage.getItem("tc.recent") || "[]");
  } catch {
    return [];
  }
}

function remember(from, to) {
  const list = [[from.uic, to.uic], ...recent().filter(([f, t]) => !(f === from.uic && t === to.uic))].slice(0, 4);
  try {
    localStorage.setItem("tc.recent", JSON.stringify(list));
  } catch {
    /* private mode: no memory, no problem */
  }
  renderRecent();
}

function renderRecent() {
  const byUic = new Map((state.index ?? []).map((s) => [s.uic, s]));
  const items = recent().filter(([f, t]) => byUic.has(f) && byUic.has(t));
  show("recent", items.length ? el("p", { class: "label" }, "Vos derniers trajets") : "", items.map(([f, t]) =>
    el("button", { type: "button", class: "chip", onclick: () => { setStation("from", byUic.get(f)); setStation("to", byUic.get(t)); search(); } },
      byUic.get(f).name, el("span", { class: "sep" }, "→"), byUic.get(t).name)));
}

// ---- live highlights (secondary) -----------------------------------------------------------

async function highlights() {
  show("live", el("p", { class: "status-line" }, "Recherche des correspondances menacées…"));
  try {
    const feed = await loadFeed();
    const alerts = await loadAlerts().catch(() => null);
    const now = nowS();
    const found = [];
    for (const [uic] of busiestStations(feed, now, 15)) {
      for (const a of arrivalsAt(feed, uic, now, 45)) {
        if (a.cancelled || !a.state.hasKnown || a.plannedArr < now + 300) continue;
        for (const c of connections(feed, a.train, uic, now, state.spec, alerts)?.connections ?? []) if (!c.certain) found.push({ uic, a, c });
      }
    }
    found.sort((x, y) => y.c.risk - x.c.risk);
    const seen = new Set();
    const picked = found.filter((h) => h.c.risk >= 0.25 && !seen.has(`${h.uic}${h.a.train}`) && seen.add(`${h.uic}${h.a.train}`)).slice(0, 4);
    show("live",
      el("p", { class: "note" }, "Les correspondances menacées en ce moment par un train en retard, dans les 15 gares les plus fréquentées."),
      picked.length ? el("ul", { class: "plain" }, picked.map(({ uic, a, c }) =>
        el("li", {}, el("strong", {}, stationName(uic)), ` : le ${trainTag(a)} arrive avec ${lateText(a.state.knownDelay)} ; correspondance avec le ${trainTag(c)} de ${clock(c.plannedDep)} `,
          el("span", { class: c.risk >= 0.4 ? "bad" : "late" }, riskWords(c.risk)), ".")))
        : el("p", {}, "Rien d'inquiétant en ce moment."));
  } catch (e) {
    show("live", el("p", { class: "banner" }, `Indisponible pour l'instant : ${e.message}.`));
  }
}

// ---- init ----------------------------------------------------------------------------------

/** Daily check in "Comment c'est calculé": what the site announced on a day its models never saw
 *  vs what happened (model/monitoring.json, written by the nightly job). */
function showQuality(doc) {
  const days = doc?.entries ?? [];
  if (!days.length) return;
  const served = (e) => (e.plan.enabled ? e.plan.predicted : e.rate_table.predicted); // what the site showed
  const per100 = (x) => Math.round(100 * x);
  const last = days[days.length - 1];
  const week = days.slice(-7);
  const mean = (f) => week.reduce((a, e) => a + f(e), 0) / week.length;
  const [, m, d] = last.day.split("-");
  $("quality").hidden = false;
  $("quality").replaceChildren(`Contrôle chaque nuit, sur un jour que les calculs n'avaient pas vu : le ${d}/${m}, ${per100(last.missed_rate)} correspondances sur 100 ont été ratées ; le site en annonçait ${per100(served(last))}.`
    + (week.length > 1 ? ` Sur les ${week.length} derniers jours : ${per100(mean((e) => e.missed_rate))} ratées sur 100, ${per100(mean(served))} annoncées.` : ""));
}

async function init() {
  $("near").append(icon("locate"));
  $("swap").append(icon("swap"));
  document.querySelector("#help .close").append(icon("close"));
  $("help").addEventListener("click", (e) => { if (e.target.id === "help") e.target.close(); }); // tap outside the sheet
  stationField("from");
  stationField("to");
  $("swap").addEventListener("click", () => {
    const [f, t] = [state.from, state.to];
    setStation("from", t);
    setStation("to", f);
  });
  $("near").addEventListener("click", () => {
    if (!navigator.geolocation || !state.index) return;
    $("near").disabled = true;
    navigator.geolocation.getCurrentPosition(
      (p) => {
        const s = nearestStation(state.index, p.coords.latitude, p.coords.longitude);
        if (s) setStation("from", s);
        $("near").disabled = false;
        $("to").focus();
      },
      () => { $("near").disabled = false; },
      { timeout: 10000, maximumAge: 600000 },
    );
  });
  for (const b of document.querySelectorAll("[data-when]")) {
    b.addEventListener("click", () => {
      state.when = b.dataset.when;
      for (const x of document.querySelectorAll("[data-when]")) x.setAttribute("aria-pressed", String(x === b));
      $("time").hidden = state.when === "now";
    });
  }
  $("trip-form").addEventListener("submit", search);
  $("live-open").addEventListener("toggle", (e) => { if (e.target.open) highlights(); });
  try {
    fetch("model/monitoring.json").then((r) => (r.ok ? r.json() : null), () => null).then(showQuality);
    const [spec, rates, plan, stations, tt, idf] = await Promise.all([
      fetch("model/connection.json").then((r) => r.json()),
      fetch("model/connection_rates.json").then((r) => r.json()),
      // booking-time model (optional: the rate table applies without it)
      fetch("model/plan.json").then((r) => (r.ok ? r.json() : null), () => null),
      stationsData(),
      timetableFor(ymd(nowS())),
      // stations reached only by metro / RER / tram (optional)
      fetch("geo/idf-stations.json").then((r) => (r.ok ? r.json() : null), () => null),
    ]);
    const areas = idf?.areas ?? [];
    state.areas = Object.fromEntries(areas.map((a) => [a[0], a]));
    Object.assign(state, { spec, rates, plan, stations, index: stationIndex(stations, rawTimetableShape(tt), areas) });
    renderRecent();
    show("status", "");
    $("go").disabled = false;
    loadFeed().catch(() => show("live-status", "Retards en direct indisponibles pour l'instant."));
  } catch (e) {
    show("status", `Service indisponible pour l'instant : ${e.message}.`);
  }
}

/** stationIndex() takes the raw timetable shape; rebuild it from the loaded one. */
function rawTimetableShape(tl) {
  const stations = [...tl.byUic.keys()];
  const at = new Map(stations.map((u, i) => [u, i]));
  return { stations, trips: tl.trips.map((t) => [t.train, 0, t.stops.flatMap((s) => [at.get(s.uic), s.arr, s.dep])]) };
}

init();
startAnalytics();
