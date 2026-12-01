import { arrivalsAt, busiestStations, connections, decodeFeed, prepare, runState } from "./core.mjs";
import { assess, loadTimetable, nearestStation, plan, reliabilityLabel, riskWords, searchStations, stationIndex } from "./plan.mjs";

const FEED_URL = "https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-trip-updates";
const $ = (id) => document.getElementById(id);
const nowS = () => Date.now() / 1000;
const ymd = (epoch) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(epoch * 1000)).replaceAll("-", "");
const hhmmFmt = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" });
const clock = (epoch) => hhmmFmt.format(new Date(epoch * 1000));
const minText = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const duration = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}` : `${m} min`);

const state = { spec: null, rates: null, stations: {}, tables: {}, index: null, feed: null, feedAt: 0, from: null, to: null, when: "now", journeys: [] };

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
const show = (id, ...nodes) => $(id).replaceChildren(...nodes);
const stationName = (uic) => state.stations[uic]?.[0] ?? `Gare ${uic}`;
const delayText = (d) => (d == null ? "" : d >= 1 ? `+${Math.round(d)} min` : "à l'heure");

// ---- data ----------------------------------------------------------------------------------

async function timetableFor(day) {
  if (!state.tables[day]) {
    const res = await fetch(`geo/timetable-${day}.json`);
    if (!res.ok) throw new Error(`horaires du ${day.slice(6)}/${day.slice(4, 6)} pas encore publiés`);
    state.tables[day] = loadTimetable(await res.json());
  }
  return state.tables[day];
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
        el("span", {}, s.name), el("span", { class: "muted small" }, `${s.weight} trains/jour`))));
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
  remember(state.from, state.to);
  show("results", el("p", { class: "muted" }, "Recherche des trajets…"));
  try {
    const { day, afterMin, now } = requestedStart();
    const tl = await timetableFor(day);
    const after = afterMin ?? Math.floor((now - tl.midnight) / 60) - 2;
    const journeys = plan(tl, state.from.uic, state.to.uic, after, 6);
    state.journeys = { tl, list: journeys };
    renderJourneys();
    loadFeed().then(renderJourneys).catch(() => show("live-status", "Retards en direct indisponibles : horaires prévus seulement."));
  } catch (e) {
    show("results", el("p", { class: "warn" }, `Impossible de chercher : ${e.message}.`));
  }
}

function renderJourneys() {
  const { tl, list } = state.journeys;
  if (!list.length) {
    return show("results", el("p", { class: "muted" },
      `Aucun trajet direct ou avec une seule correspondance de ${stationName(state.from.uic)} à ${stationName(state.to.uic)} dans les 4 heures qui suivent.`));
  }
  const ctx = { feed: state.feed, spec: state.spec, rates: state.rates, timetable: tl };
  const now = nowS();
  const assessed = list.map((j) => assess(ctx, j, now));
  show("results",
    el("p", { class: "muted" }, `${stationName(state.from.uic)} → ${stationName(state.to.uic)} · touchez un trajet pour le détail`),
    legend(),
    el("div", { class: "jhead", "aria-hidden": "true" },
      el("span", {}, "Départ → Arrivée"), el("span", {}, "Durée"), el("span", {}, "Trains et correspondance"), el("span", {}, "Fiabilité")),
    el("ul", { class: "journeys" }, assessed.map((j, i) => journeyCard(j, assessed.slice(i + 1), tl, now))));
}

/** What each piece of a journey means. Open by default where there is room (desktop). */
function legend() {
  const wide = window.matchMedia("(min-width: 720px)").matches;
  const item = (term, text) => el("div", { class: "lg-item" }, el("dt", {}, term), el("dd", {}, text));
  return el("details", { class: "legend", open: wide },
    el("summary", {}, "Comment lire ces résultats"),
    el("dl", {},
      item("Départ → Arrivée", "Heures prévues au départ de votre gare et à l'arrivée finale (heure de Paris)."),
      item("Durée", "Temps total du trajet, correspondance comprise."),
      item("Trains et correspondance", "Les trains à prendre, dans l'ordre, puis la gare où changer et le temps prévu entre l'arrivée du premier et le départ du second. « En direct +5 min » : retard actuel du premier train."),
      item("Fiabilité", el("span", {},
        "Chance d'avoir toutes vos correspondances, en comptant 3 min pour changer de quai et les trains supprimés. ",
        el("span", { class: "low" }, "Fiable"), " : 90 % et plus · ", el("span", { class: "mid" }, "Assez fiable"), " : 75 à 90 % · ",
        el("span", { class: "high" }, "Risqué"), " : moins de 75 %. Dans l'heure qui précède la correspondance, le calcul utilise les retards en direct de vos trains ; plus tôt, c'est la part des correspondances semblables (même marge, même type de train) réussies ces dernières semaines.")),
      item("Direct", "Pas de correspondance, donc pas de risque d'en rater une. Cela ne dit pas si le train sera à l'heure.")));
}

function trainTag(trip) {
  const short = { "Train TER": "TER", "TGV INOUI": "TGV", INTERCITES: "Intercités", "INTERCITES de nuit": "Intercités de nuit" };
  return `${short[trip.category] ?? trip.category} ${trip.train}`;
}

function liveDelay(trip, uic, now) {
  if (!state.feed) return null;
  const run = prepare(state.feed).trips.find((t) => t.train === trip.train);
  if (!run) return null;
  const k = run.stops.findIndex((s) => s.uic === uic);
  if (run.cancelled) return { cancelled: true };
  const st = runState(run.stops, k >= 0 ? k + 1 : run.stops.length, null, now);
  return st.hasKnown ? { delay: st.knownDelay } : null;
}

function journeyCard(j, later, tl, now) {
  const direct = j.legs.length === 1;
  const [label, tone] = direct ? ["Direct", "low"] : reliabilityLabel(j.reliability);
  const first = j.legs[0];
  const live = liveDelay(first.trip, first.trip.stops[first.from].uic, now);
  const change = direct ? "sans correspondance" : `1 correspondance à ${stationName(j.connections[0].uic)} (${Math.round(j.connections[0].gap)} min)`;
  const details = el("div", { class: "details", hidden: true }, journeyDetails(j, later, tl, now));
  const card = el("li", { class: "journey" },
    el("button", { type: "button", class: "journey-head", "aria-expanded": "false", onclick: (e) => {
      details.hidden = !details.hidden;
      e.currentTarget.setAttribute("aria-expanded", String(!details.hidden));
    } },
      el("div", { class: "c-times" },
        el("span", { class: "lbl" }, "Départ "), el("strong", {}, minText(j.dep)), " → ",
        el("span", { class: "lbl" }, "arrivée "), el("strong", {}, minText(j.arr))),
      el("div", { class: "c-dur muted" }, el("span", { class: "lbl" }, "Durée "), duration(j.arr - j.dep)),
      el("div", { class: "c-trains" }, j.legs.map((l) => trainTag(l.trip)).join(" puis "),
        el("div", { class: "muted small" }, change,
          live?.cancelled ? el("span", { class: "high" }, " · supprimé") : live?.delay >= 1 ? el("span", { class: "mid" }, ` · en direct ${delayText(live.delay)}`) : "")),
      el("div", { class: "c-rel" }, el("span", {
        class: `pill ${tone}`,
        title: direct ? "Sans correspondance : aucun risque d'en rater une."
          : `Environ ${Math.round(100 * j.reliability)} chances sur 100 d'avoir votre correspondance (${j.connections[0].source === "live" ? "d'après les retards en direct" : "d'après les correspondances semblables des dernières semaines"}).`,
      }, direct ? label : `${label} · ${Math.round(100 * j.reliability)} %`))),
    details);
  return card;
}

function journeyDetails(j, later, tl, now) {
  const rows = [];
  j.legs.forEach((leg, i) => {
    const a = leg.trip.stops[leg.from];
    const b = leg.trip.stops[leg.to];
    rows.push(el("div", { class: "leg" },
      el("div", { class: "when" }, minText(a.dep >= 0 ? a.dep : a.arr)),
      el("div", {}, el("strong", {}, trainTag(leg.trip)), ` ${stationName(a.uic)} → ${stationName(b.uic)}`,
        el("div", { class: "muted small" }, `arrivée prévue ${minText(b.arr >= 0 ? b.arr : b.dep)}`))));
    const c = j.connections[i];
    if (!c) return;
    const why = c.certain ? c.certain
      : c.source === "live" ? `d'après les retards en direct${c.liveA?.knownDelay >= 1 ? ` (votre train a ${delayText(c.liveA.knownDelay)})` : ""}`
        : "d'après les correspondances observées ces dernières semaines";
    rows.push(el("div", { class: `conn ${c.risk >= 0.4 ? "high" : c.risk >= 0.15 ? "mid" : "low"}` },
      el("strong", {}, `Correspondance à ${stationName(c.uic)} : ${Math.round(c.gap)} min`),
      el("div", {}, `${riskWords(c.risk)} — ${why}.`)));
  });
  if (j.legs.length > 1 && j.reliability < 0.75) {
    const safer = later.find((o) => o.legs.length === 1 || o.reliability >= 0.9);
    if (safer) rows.push(el("p", { class: "tip" }, `Plus sûr : le trajet de ${minText(safer.dep)} (arrivée ${minText(safer.arr)}, ${safer.legs.length === 1 ? "direct" : `fiabilité ${Math.round(100 * safer.reliability)} %`}).`));
  }
  return rows;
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
    const now = nowS();
    const found = [];
    for (const [uic] of busiestStations(feed, now, 15)) {
      for (const a of arrivalsAt(feed, uic, now, 45)) {
        if (a.cancelled || !a.state.hasKnown || a.plannedArr < now + 300) continue;
        for (const c of connections(feed, a.train, uic, now, state.spec)?.connections ?? []) if (!c.certain) found.push({ uic, a, c });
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
    const [spec, rates, stations, tt] = await Promise.all([
      fetch("model/connection.json").then((r) => r.json()),
      fetch("model/connection_rates.json").then((r) => r.json()),
      fetch("geo/stations.json").then((r) => r.json()),
      timetableFor(ymd(nowS())),
    ]);
    Object.assign(state, { spec, rates, stations, index: stationIndex(stations, rawTimetableShape(tt)) });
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
