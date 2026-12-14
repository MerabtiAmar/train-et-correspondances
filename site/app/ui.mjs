import { indexAlerts, tripAlerts } from "./alerts.mjs";
import { startAnalytics } from "./analytics.mjs";
import { ALERTS_URL, arrivalsAt, busiestStations, connections, decodeFeed, FEED_URL, prepare, runState } from "./core.mjs";
import { lookup, pctText, punctBasis, punctLine, punctSentence, shardOf, shares } from "./punctuality.mjs";
import { calendar, googleLink, journeyEvents, journeySummary, saveIcs, trainPage } from "./ics.mjs";
import { accessLinks, assess, combineTimetables, expectedLoss, liveRun, loadTimetable, missedPlan, nearestStation, plan, reliabilityLabel, riskWords, searchStations, stationIndex, stationTransfers, withLinks } from "./plan.mjs";

const $ = (id) => document.getElementById(id);
const nowS = () => Date.now() / 1000;
const ymd = (epoch) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(epoch * 1000)).replaceAll("-", "");
const hhmmFmt = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" });
const clock = (epoch) => hhmmFmt.format(new Date(epoch * 1000));
const minText = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}${m >= 1440 ? " (J+1)" : ""}`;
const duration = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);

const state = { spec: null, rates: null, stations: {}, areas: {}, access: {}, tables: {}, index: null, feed: null, feedAt: 0, alerts: null, alertsAt: 0, punct: { meta: null, shards: {} }, from: null, to: null, when: "now", journeys: [] };

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) node.append(c instanceof Node ? c : String(c));
  return node;
}
// Accepts nodes, strings and (nested) arrays of them; empty values are skipped.
const show = (id, ...nodes) => $(id).replaceChildren(...nodes.flat(Infinity).filter((n) => n != null && n !== false && n !== ""));
const stationName = (uic) => state.stations[uic]?.[0] ?? state.areas[uic]?.[1] ?? `Gare ${uic}`;
const chance = (c) => Math.round(100 * (1 - c.risk)); // % chance to make one connection
const delayText = (d) => (d == null ? "" : d >= 1 ? `+${Math.round(d)} min` : "à l'heure");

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
    input.value = s.name;
    list.hidden = true;
    if (key === "from" && !state.to) $("to").focus();
  };
  const render = () => {
    list.replaceChildren(...options.map((s, i) =>
      el("li", { role: "option", class: i === active ? "active" : "", "aria-selected": i === active, onmousedown: (e) => { e.preventDefault(); pick(s); } },
        el("span", {}, s.name), el("span", { class: "muted small" }, s.idf ? s.lines : `${s.weight} trains/jour`))));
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
  $(key).value = s?.name ?? "";
}

// ---- search --------------------------------------------------------------------------------

function requestedStart() {
  const now = nowS();
  if (state.when === "now") return { day: ymd(now), afterMin: null, now };
  const [h, m] = ($("time").value || "08:00").split(":").map(Number);
  const day = ymd(now + (state.when === "tomorrow" ? 86400 : 0));
  return { day, afterMin: h * 60 + m, now };
}

async function search(ev) {
  ev?.preventDefault();
  if (!state.from || !state.to) return show("results", el("p", { class: "warn" }, "Choisissez une gare de départ et une gare d'arrivée dans les suggestions."));
  if (state.from.uic === state.to.uic) return show("results", el("p", { class: "warn" }, "Départ et arrivée sont la même gare."));
  if (state.from.idf && state.to.idf) {
    return show("results", el("p", { class: "muted" }, "Les deux gares sont desservies seulement par le métro, le RER, le Transilien ou le tram : ce site calcule les trajets en train SNCF. Pour ce trajet, consultez Île-de-France Mobilités."));
  }
  remember(state.from, state.to);
  queue.length = 0; // plan B searches of the previous results are no longer needed
  show("results", el("p", { class: "muted" }, "Recherche des trajets…"));
  try {
    const { day, afterMin, now } = requestedStart();
    const base = await timetableFor(day);
    const after = afterMin ?? Math.floor((now - base.midnight) / 60) - 2;
    let tl = await timetableFrom(day, after);
    if (state.from.idf || state.to.idf) {
      const access = await accessFor(day);
      if (!access) throw new Error("temps de trajet en Île-de-France pas encore publiés pour ce jour");
      tl = withLinks(tl, accessLinks(access, [state.from.uic, state.to.uic]));
    }
    const journeys = plan(tl, state.from.uic, state.to.uic, after, 6);
    state.journeys = { tl, list: journeys };
    renderJourneys();
    loadFeed().then(renderJourneys).catch(() => show("live-status", "Retards en direct indisponibles : horaires prévus seulement."));
    loadAlerts().then(renderJourneys).catch(() => {}); // alerts are a plus: the page works without them
    loadPunctuality(journeys).then((fresh) => fresh && renderJourneys()).catch(() => {});
  } catch (e) {
    show("results", el("p", { class: "warn" }, `Impossible de chercher : ${e.message}.`));
  }
}

function renderJourneys() {
  const { tl, list } = state.journeys;
  if (!list.length) {
    return show("results", el("p", { class: "muted" },
      `Aucun trajet de ${stationName(state.from.uic)} à ${stationName(state.to.uic)} au départ dans les 4 heures qui suivent.`));
  }
  const ctx = { feed: state.feed, spec: state.spec, rates: state.rates, plan: state.plan, alerts: state.alerts, timetable: tl };
  const now = nowS();
  const assessed = list.map((j) => assess(ctx, j, now));
  const tip = (text, label) => el("span", { "data-tip": text, tabindex: "0" }, label);
  show("results",
    el("div", { class: "rhead" },
      el("span", { class: "muted" }, `${stationName(state.from.uic)} → ${stationName(state.to.uic)} · touchez un trajet pour le détail`),
      el("button", { type: "button", class: "info", "aria-label": "Comment lire ces résultats", onclick: () => $("help").showModal() }, "ⓘ")),
    el("div", { class: "jhead" },
      tip("Heures prévues de départ de votre gare et d'arrivée finale (heure de Paris).", "Départ → Arrivée"),
      tip("Temps total du trajet, correspondances comprises.", "Durée"),
      tip("Les trains à prendre dans l'ordre, les gares où changer et le temps prévu pour chaque changement. « En direct +5 min » : retard actuel du premier train.", "Trains et correspondances"),
      tip("Chance d'avoir toutes vos correspondances (3 min pour changer de quai, suppressions comprises). Vert : 90 % et plus · orange : 75 à 90 % · rouge : moins de 75 %.", "Fiabilité")),
    el("ul", { class: "journeys" }, assessed.map((j, i) => journeyCard(j, assessed.slice(i + 1), tl, now))));
}

function trainTag(trip) {
  const short = { "Train TER": "TER", "TGV INOUI": "TGV", INTERCITES: "Intercités", "INTERCITES de nuit": "Intercités de nuit" };
  return `${short[trip.category] ?? trip.category} ${trip.train}`;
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

// "en métro 4 puis RER B" -> "Métro 4 puis RER B"; "à pied" -> "À pied"
function modeTitle(mode) {
  const m = mode.replace(/^en /, "");
  return m.charAt(0).toUpperCase() + m.slice(1);
}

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
    const last = j.legs[j.legs.length - 1];
    const to = j.endWalk?.to ?? last.trip.stops[last.to].uic;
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

const lossText = (minutes, atLeast) => (minutes < 1 ? "moins d'1 min" : `${atLeast ? "au moins " : ""}${duration(Math.round(minutes))}`);

/** "≈ +24 min en moyenne" under the reliability pill, filled once the plan B searches are done. */
function lossLine(j, tl) {
  if (!j.connections.length) return "";
  const line = el("span", { class: "c-loss" });
  withMissed(j, tl, (plans) => {
    const { total, atLeast } = expectedLoss(j, plans);
    line.textContent = total < 1 ? "< 1 min en moyenne" : `${atLeast ? "≥" : "≈"} +${duration(Math.round(total))} en moyenne`;
    line.dataset.tip = "Temps perdu en moyenne à cause des correspondances ratées : pour chacune, la chance de la rater × le retard jusqu'au train suivant. Les retards des trains eux-mêmes ne sont pas comptés."
      + (atLeast ? " Une correspondance n'a pas de train de secours dans les 4 heures." : "");
  });
  return line;
}

function journeyCard(j, later, tl, now) {
  const across = j.crossing; // no train: metro / RER / on foot only
  const direct = j.legs.length === 1;
  const oneTrain = direct && (j.startWalk || j.endWalk); // metro / RER before or after the train
  const alerts = j.legs.flatMap((l) => tripAlerts(state.alerts, l.trip));
  const severe = alerts.filter((a) => a.severe);
  const cancelled = alerts.some((a) => a.kind === "suppression");
  const [label, tone] = across ? ["Sans train", "neutral"]
    : direct && cancelled ? ["Alerte : train supprimé", "high"]
      : direct ? [oneTrain ? "Un seul train" : "Direct", "low"] : reliabilityLabel(j.reliability);
  const first = j.legs[0];
  const last = j.legs[j.legs.length - 1];
  const from = across?.from ?? j.startWalk?.from ?? first.trip.stops[first.from].uic;
  const to = across?.to ?? j.endWalk?.to ?? last.trip.stops[last.to].uic;
  const live = first ? liveDelay(first.trip, first.from, tl, now) : null;
  const where = (c) => (c.walk ? `${stationName(c.uic)} → ${stationName(c.toUic)} (${c.walk.mode}, marge ${Math.round(c.gap)} min)` : `${stationName(c.uic)} (${Math.round(c.gap)} min)`);
  const n = j.connections.length;
  const change = across ? "transports d'Île-de-France, attente comprise"
    : direct ? "sans correspondance" : n === 1 ? `1 correspondance à ${where(j.connections[0])}` : `${n} correspondances : ${j.connections.map(where).join(", ")}`;
  const summary = [
    j.startWalk && `départ ${j.startWalk.mode} jusqu'à ${stationName(j.startWalk.to)} (${j.startWalk.min} min)`,
    change,
    j.endWalk && `fin ${j.endWalk.mode} depuis ${stationName(j.endWalk.from)} (${j.endWalk.min} min)`,
  ].filter(Boolean).join(" · ");
  const anyLive = j.connections.some((c) => c.source === "live");
  let details = null; // built on first opening: the "if you miss it" searches take some time
  const card = el("li", { class: "journey" },
    el("button", { type: "button", class: "journey-head", "aria-expanded": "false", onclick: (e) => {
      if (!details) card.append(details = el("div", { class: "details" }, journeyDetails(j, later, tl, now)));
      else details.hidden = !details.hidden;
      e.currentTarget.setAttribute("aria-expanded", String(!details.hidden));
    } },
      el("div", { class: "c-times", "data-tip": `Départ à ${minText(j.dep)} de ${stationName(from)}, arrivée ${across || j.endWalk ? "vers" : "prévue à"} ${minText(j.arr)} à ${stationName(to)}.` },
        el("strong", {}, minText(j.dep)), " → ", el("strong", {}, minText(j.arr))),
      el("div", { class: "c-dur muted", "data-tip": `${duration(j.arr - j.dep)} de trajet au total${across ? ", attente comprise" : direct ? "" : n === 1 ? ", correspondance comprise" : ", correspondances comprises"}.` }, duration(j.arr - j.dep)),
      el("div", { class: "c-trains", "data-tip": steps(j) }, across ? modeTitle(across.mode) : j.legs.map((l) => trainTag(l.trip)).join(" puis "),
        el("div", { class: "muted small" }, summary,
          live?.cancelled ? el("span", { class: "high" }, " · supprimé") : live?.delay >= 1 ? el("span", { class: "mid" }, ` · en direct ${delayText(live.delay)}`) : "",
          // the live feed already says "supprimé": no second flag for the same news
          severe.length && !(cancelled && live?.cancelled) ? el("span", { class: cancelled ? "high" : "mid" }, ` · ⚠ ${cancelled ? "train annoncé supprimé" : `alerte SNCF : ${severe[0].label.toLowerCase()}`}`) : "")),
      el("div", { class: "c-rel" }, el("span", {
        class: `pill ${tone}`,
        "data-tip": across ? `Pas de train SNCF : ${across.mode}, environ ${across.min} min attente comprise (pire cas de l'heure), d'après les horaires prévus d'Île-de-France Mobilités. Pas de prévision de retard pour ces transports.`
          : direct && cancelled ? "Une alerte SNCF annonce ce train supprimé (peut-être seulement sur une partie du parcours) : vérifiez avant de partir. Le détail du trajet donne le texte de l'alerte."
          : oneTrain ? "Un seul train, donc pas de correspondance entre trains. Le métro ou le RER est compté au pire cas de l'heure, avec 5 min de marge avant le train."
            : direct ? `Sans correspondance : rien à rater.${punctOf(first) ? ` ${punctSentence(punctOf(first), stationName(to))}` : ""}`
            : `Environ ${Math.round(100 * j.reliability)} chances sur 100 d'avoir ${n === 1 ? "votre correspondance" : `vos ${n} correspondances`}, ${anyLive ? "d'après les retards en direct de vos trains" : j.connections.some((c) => c.source === "model") ? "d'après les correspondances des dernières semaines (même gare, mêmes trains, même heure, même marge)" : "d'après les correspondances semblables (même marge, même type de train) des dernières semaines"}.${n > 1 ? ` Une par une : ${j.connections.map((c) => `${stationName(c.uic)} ${chance(c)} %`).join(", ")}.` : ""}`,
      }, across || direct ? label : `${label} · ${Math.round(100 * j.reliability)} %`), direct && !across ? punctSpan(first) : lossLine(j, tl))));
  card.classList.toggle("alerted", cancelled);
  return card;
}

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

function steps(j) {
  if (j.crossing) return `${modeTitle(j.crossing.mode)} de ${stationName(j.crossing.from)} à ${stationName(j.crossing.to)}, environ ${j.crossing.min} min attente comprise.`;
  const parts = [];
  if (j.startWalk) parts.push(`Rejoignez ${stationName(j.startWalk.to)} ${j.startWalk.mode} (environ ${j.startWalk.min} min)`);
  j.legs.forEach((l, i) => {
    const a = l.trip.stops[l.from];
    const b = l.trip.stops[l.to];
    const verb = i === 0 ? (j.startWalk ? "puis prenez" : "Prenez") : l.walk ? `rejoignez ${stationName(a.uic)} ${l.walk.mode} (environ ${l.walk.min} min), puis prenez` : "puis";
    parts.push(`${verb} le ${trainTag(l.trip)} de ${stationName(a.uic)} (${minText(a.dep >= 0 ? a.dep : a.arr)}) à ${stationName(b.uic)} (${minText(b.arr >= 0 ? b.arr : b.dep)})`);
  });
  if (j.endWalk) parts.push(`puis rejoignez ${stationName(j.endWalk.to)} ${j.endWalk.mode} (environ ${j.endWalk.min} min)`);
  return parts.join(", ") + ".";
}

/** One SNCF alert under the train it concerns: kind, then its text (shortened). */
function alertBox(a) {
  const sev = a.kind === "suppression" ? "sev-high" : a.severe ? "sev-mid" : "sev-low";
  const text = a.text.length > 260 ? `${a.text.slice(0, 257).trimEnd()}…` : a.text;
  return el("div", { class: `alert ${sev}`, title: a.text.length > 260 ? a.text : null },
    el("strong", {}, `⚠ Alerte SNCF · ${a.label}`), text ? el("div", {}, text) : "");
}

/** "à l'heure 83 % · 15 min+ 8 %" under the pill of a direct journey. */
function punctSpan(leg) {
  const d = punctOf(leg);
  if (!d) return "";
  return el("span", { class: "c-loss", "data-tip": punctSentence(d, stationName(leg.trip.stops[leg.to].uic)) }, punctLine(d));
}

/** Under each ride: how this train arrived at the traveller's station these last 4 weeks, as a
 *  bar (on time, 5-15 min late, 15 min or more, cancelled) with its legend and its basis. */
function punctBox(leg) {
  const d = punctOf(leg);
  if (!d) return "";
  const s = shares(d);
  const parts = [["p-ok", s.onTime, "à l'heure"], ["p-5", s.late5, "5 à 15 min"], ["p-15", s.late15, "15 min ou plus"], ["p-x", s.cancelled, "supprimé"]];
  return el("div", { class: "punct" },
    el("div", { class: "small" }, el("strong", {}, `Ponctualité à ${stationName(leg.trip.stops[leg.to].uic)}`), " · ces 4 dernières semaines"),
    el("div", { class: "pbar", role: "img", "aria-label": parts.map(([, x, label]) => `${label} ${pctText(x)}`).join(", ") },
      parts.map(([cls, x, label]) => (x >= 0.005 ? el("span", { class: `pseg ${cls}`, style: `width:${(100 * x).toFixed(1)}%`, title: `${label} : ${pctText(x)}` }) : ""))),
    el("div", { class: "plegend small" }, parts.map(([cls, x, label]) => el("span", {}, el("span", { class: `pdot ${cls}` }), `${label} ${pctText(x)}`))),
    el("div", { class: "muted small" }, `${punctBasis(d).charAt(0).toUpperCase()}${punctBasis(d).slice(1)}. « À l'heure » : moins de 5 min de retard.`));
}

function planB(text) {
  return el("div", { class: "planb" }, el("strong", {}, "Si vous la ratez : "), text);
}

/** Journey details as a timeline: each departure and arrival on its own line (time in bold, dot,
 *  station), the ride between them (train, direction, duration), the change between two trains,
 *  and the metro / RER / walk parts on a dotted line. */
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
  const badges = [];
  j.legs.forEach((leg, i) => {
    const a = leg.trip.stops[leg.from];
    const b = leg.trip.stops[leg.to];
    const terminus = leg.trip.stops[leg.trip.stops.length - 1].uic;
    const live = i === 0 ? liveDelay(leg.trip, leg.from, tl, now) : null;
    rows.push(stop("dep", dep(a), a.uic, i === 0 && !j.startWalk ? "départ" : ""));
    rows.push(el("div", { class: "tl-row tl-ride" },
      el("div", { class: "tl-time" }),
      el("div", { class: "tl-rail" }),
      el("div", { class: "tl-body" }, el("strong", {}, el("a", { href: trainPage(".", leg.trip, leg.from, leg.to), target: "_blank", rel: "noopener", title: "Horaires, retards et ponctualité de ce train" }, trainTag(leg.trip))),
        terminus !== b.uic ? ` direction ${stationName(terminus)}` : "", ` · ${duration(arr(b) - dep(a))}`,
        live?.cancelled ? el("span", { class: "high" }, " · supprimé") : live?.delay >= 1 ? el("span", { class: "mid" }, ` · en direct ${delayText(live.delay)}`) : "",
        tripAlerts(state.alerts, leg.trip).map(alertBox), punctBox(leg))));
    rows.push(stop("arr", arr(b), b.uic, i === j.legs.length - 1 && !j.endWalk ? "arrivée" : ""));
    const c = j.connections[i];
    if (!c) return;
    const why = c.certain ? c.certain
      : c.source === "live" ? `d'après les retards en direct${c.liveA?.knownDelay >= 1 ? ` (votre train a ${delayText(c.liveA.knownDelay)})` : ""}`
        : c.source === "alert" ? "une alerte SNCF annonce un train de cette correspondance supprimé ; dans ce cas, 2 correspondances sur 3 sont ratées"
        : c.source === "model" ? "estimé d'après les correspondances des dernières semaines dans cette gare, avec ces trains, à cette heure"
          : "d'après les correspondances observées ces dernières semaines";
    rows.push(el("div", { class: "tl-row tl-change" },
      el("div", { class: "tl-time" }),
      el("div", { class: "tl-rail" }),
      // same scale as the journey pill: green >= 90 %, orange 75-90 %, red below
      el("div", { class: `conn ${reliabilityLabel(1 - c.risk)[1]}` },
        el("div", { class: "conn-head" },
          el("strong", {}, c.walk
            ? `Changement de gare ${c.walk.mode}, environ ${c.walk.min} min (arrivée vers ${minText(arr(b) + c.walk.min)}), puis ${Math.round(c.gap)} min de marge`
            : `Correspondance : ${Math.round(c.gap)} min pour changer de train`),
          el("span", { class: "conn-tags" },
            badges[i] = el("span", {}),
            el("span", { class: `pill ${reliabilityLabel(1 - c.risk)[1]}` }, `${reliabilityLabel(1 - c.risk)[0]} · ${chance(c)} %`))),
        el("div", {}, `${riskWords(c.risk)} — ${why}.`),
        planB(planTexts[i] = el("span", {}, "recherche du train suivant…")))));
  });
  if (j.endWalk) rows.push(walkRow(j.endWalk), stop("arr", j.arr, j.endWalk.to, "arrivée"));
  const out = [el("div", { class: "tl" }, rows)];
  if (j.crossing || j.startWalk || j.endWalk) {
    out.push(el("p", { class: "muted small" }, "Temps en métro, RER ou à pied : estimation d'après les horaires prévus d'Île-de-France Mobilités, marche dans les gares et attente comprises (pire cas de l'heure)."));
  }
  if (j.connections.length) {
    const loss = el("div", {}, "Temps perdu en moyenne : calcul…");
    out.push(el("div", { class: "sum" },
      j.connections.length > 1 ? el("div", {}, `Fiabilité du trajet : ${j.connections.map((c) => `${chance(c)} %`).join(" × ")} ≈ ${Math.round(100 * j.reliability)} % (on multiplie les chances de chaque correspondance).`) : "",
      loss));
    out.push(el("p", { class: "muted small" }, "Billet : avec un ",
      el("a", { href: "https://www.sncf-voyageurs.com/fr/contactez-nous/en-cas-de-retard/billet-direct/", target: "_blank", rel: "noopener" }, "billet unique pour tout le trajet"),
      ", la SNCF vous replace sans frais dans le train suivant si un aléa vous fait rater une correspondance ; avec des billets séparés, ce n'est pas garanti."));
    withMissed(j, tl, (plans) => {
      plans.forEach((b, i) => planTexts[i].replaceChildren(missedText(j, b)));
      const { total, parts, atLeast } = expectedLoss(j, plans);
      const order = parts.map((p, i) => [p, i]).sort((a, b) => b[0] - a[0]);
      const [top, second] = order;
      // the connection that costs the most time on average, when it clearly stands out
      if (second && top[0] >= 1 && top[0] >= 1.5 * second[0]) {
        badges[top[1]].replaceChildren(el("span", { class: "badge", "data-tip": `Celle qui vous fera perdre le plus de temps en moyenne (≈ ${lossText(top[0])}) : la chance de la rater × le retard si vous la ratez.` }, "la plus pénalisante"));
      }
      const c0 = j.connections[0];
      const why = parts.length === 1
        ? plans[0] ? ` (${Math.round(100 * c0.risk)} % de risque × ${duration(Math.max(plans[0].arr - j.arr, 0))} si vous la ratez)` : " (pas de train de secours dans les 4 heures)"
        : top[0] >= 0.6 * total && total >= 1 ? `, surtout à ${stationName(j.connections[top[1]].uic)} (≈ ${lossText(top[0])})` : "";
      loss.textContent = `Temps perdu en moyenne : ${total < 1 ? "moins d'1 min" : `${atLeast ? "au moins " : "≈ "}${duration(Math.round(total))}`}${why}.`;
    });
  }
  if (j.legs.length) out.push(calendarRow(j, tl));
  if (j.legs.length > 1 && j.reliability < 0.75) {
    const safer = later.find((o) => o.legs.length <= 1 || o.reliability >= 0.9);
    if (safer) out.push(el("p", { class: "tip" }, `Plus sûr : le trajet de ${minText(safer.dep)} (arrivée ${minText(safer.arr)}, ${safer.legs.length <= 1 ? "sans correspondance" : `fiabilité ${Math.round(100 * safer.reliability)} %`}).`));
  }
  return out;
}

/** Add the journey to a calendar: an .ics file (one event per train, connections and links to
 *  the train pages inside, alarm 30 min before) or a Google Calendar event for the whole trip. */
function calendarRow(j, tl) {
  const opts = { name: stationName, tag: trainTag, base: location.origin };
  const events = () => journeyEvents(j, tl.midnight, opts);
  const first = j.legs[0].trip;
  return el("div", { class: "cal" },
    el("button", { type: "button", class: "chip", onclick: () => saveIcs(calendar(events(), nowS()), `train-${first.train}-${first.day}.ics`) }, "📅 Ajouter à mon agenda (.ics)"),
    el("button", { type: "button", class: "chip", onclick: () => window.open(googleLink(journeySummary(events(), j, opts)), "_blank", "noopener") }, "Google Agenda"));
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
  show("recent", items.length ? el("span", { class: "muted small" }, "Récents : ") : "", items.map(([f, t]) =>
    el("button", { type: "button", class: "chip", onclick: () => { setStation("from", byUic.get(f)); setStation("to", byUic.get(t)); search(); } },
      `${byUic.get(f).name} → ${byUic.get(t).name}`)));
}

// ---- live highlights (secondary) -----------------------------------------------------------

async function highlights() {
  show("live", el("p", { class: "muted" }, "Calcul…"));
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
    show("live", picked.length ? el("ul", { class: "plain" }, picked.map(({ uic, a, c }) =>
      el("li", {}, el("strong", {}, stationName(uic)), ` : ${trainTag(a)} ${delayText(a.state.knownDelay)}, correspondance ${trainTag(c)} à ${clock(c.plannedDep)} — `,
        el("span", { class: c.risk >= 0.4 ? "high" : "mid" }, riskWords(c.risk)))))
      : el("p", { class: "muted" }, "Rien d'alarmant en ce moment dans les grandes gares."));
  } catch (e) {
    show("live", el("p", { class: "warn" }, `Indisponible : ${e.message}.`));
  }
}

// ---- init ----------------------------------------------------------------------------------

/** "Contrôle d'hier" in "Comment c'est calculé": what the site predicted on a day its models never
 *  saw vs what happened (model/monitoring.json, written by the nightly job). */
function showQuality(doc) {
  const days = doc?.entries ?? [];
  if (!days.length) return;
  const served = (e) => (e.plan.enabled ? e.plan.predicted : e.rate_table.predicted); // what the site showed
  const pct = (x) => `${(100 * x).toFixed(1).replace(".", ",")} %`;
  const last = days[days.length - 1];
  const week = days.slice(-7);
  const mean = (f) => week.reduce((a, e) => a + f(e), 0) / week.length;
  const [, m, d] = last.day.split("-");
  $("quality").hidden = false;
  $("quality").replaceChildren(`Contrôle quotidien, sur des jours que les modèles n'avaient pas vus : le ${d}/${m}, ${pct(last.missed_rate)} des correspondances ont été ratées, le site en prévoyait ${pct(served(last))} en moyenne`
    + (week.length > 1 ? ` ; sur les ${week.length} derniers jours, ${pct(mean((e) => e.missed_rate))} ratées pour ${pct(mean(served))} prévues.` : "."), " ", el("a", { href: "modeles.html" }, "Voir le suivi détaillé des modèles."));
}

async function init() {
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
    show("status", `Démo indisponible pour l'instant : ${e.message}.`);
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
