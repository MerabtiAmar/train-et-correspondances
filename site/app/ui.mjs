import { arrivalsAt, busiestStations, connections, decodeFeed, prepare, runState } from "./core.mjs";

const FEED_URL = "https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-trip-updates";
const FEED_MAX_AGE_S = 90;
const $ = (id) => document.getElementById(id);
const hhmm = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" });
const fmtTime = (s) => (s == null ? "?" : hhmm.format(new Date(s * 1000)));
const pct = (p) => `${Math.round(100 * p)} %`;
const nowS = () => Date.now() / 1000;

let spec = null;
let names = {};
let byName = new Map(); // station name -> uic (stations present in the live feed)
let feed = null;
let feedAt = 0;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null && c !== false) node.append(c instanceof Node ? c : String(c));
  return node;
}
const station = (uic) => names[uic] ?? `gare ${uic}`;
const delayText = (d) => (d == null ? "retard inconnu" : d >= 1 ? `+${Math.round(d)} min` : d <= -1 ? `${Math.round(d)} min` : "à l'heure");
const show = (id, ...nodes) => $(id).replaceChildren(...nodes);
const riskClass = (p) => (p >= 0.4 ? "high" : p >= 0.15 ? "mid" : "low");
const trainLabel = (cat, num) => `${cat ?? "Train"} ${num}`;

async function loadFeed(force = false) {
  if (!force && feed && nowS() - feedAt < FEED_MAX_AGE_S) return feed;
  show("status", "Chargement des trains en circulation…");
  const res = await fetch(FEED_URL, { cache: "no-store" });
  if (!res.ok) throw new Error(`flux SNCF indisponible (HTTP ${res.status})`);
  feed = decodeFeed(await res.arrayBuffer());
  feedAt = nowS();
  prepare(feed);
  show("status", `Temps réel SNCF de ${fmtTime(feed.timestamp)} · ${feed.trips.length} trains en circulation ou au départ dans l'heure. `,
    el("button", { type: "button", class: "link", onclick: () => refresh() }, "Actualiser"));
  return feed;
}

// ---- 1. live highlights ----------------------------------------------------------------------

function highlights() {
  const now = nowS();
  const found = [];
  for (const [uic] of busiestStations(feed, now, 15)) {
    for (const a of arrivalsAt(feed, uic, now, 45)) {
      if (a.cancelled || !a.state.hasKnown || a.plannedArr < now + 5 * 60) continue;
      const r = connections(feed, a.train, uic, now, spec);
      for (const c of r?.connections ?? []) if (!c.certain) found.push({ uic, a, r, c });
    }
  }
  found.sort((x, y) => y.c.risk - x.c.risk);
  const seen = new Set();
  const picked = [];
  for (const h of found) {
    const key = `${h.uic}|${h.a.train}`;
    if (seen.has(key) || h.c.risk < 0.25) continue;
    seen.add(key);
    picked.push(h);
    if (picked.length === 4) break;
  }
  if (!picked.length) {
    show("live", el("p", { class: "muted" }, "Pas de correspondance très risquée en ce moment dans les grandes gares : le réseau roule bien."));
    return;
  }
  show("live", el("ul", { class: "list" }, picked.map(({ uic, a, c }) =>
    el("li", { class: "item clickable", onclick: () => openStation(uic, a.train) },
      el("div", {},
        el("strong", {}, station(uic)), ` · arrivée du ${trainLabel(a.category, a.train)} à ${fmtTime(a.plannedArr)} `,
        el("span", { class: a.state.knownDelay >= 5 ? "mid" : "muted" }, `(${delayText(a.state.knownDelay)})`),
        el("div", { class: "muted" }, `correspondance ${trainLabel(c.category, c.train)} vers ${station(c.destinationUic)} à ${fmtTime(c.plannedDep)}, marge ${Math.round(c.gap)} min`)),
      riskBadge(c.risk)))));
}

function riskBadge(p) {
  return el("div", { class: `risk ${riskClass(p)}` },
    el("span", { class: "bar" }, el("span", { style: `width:${Math.max(3, Math.round(100 * p))}%` })), `${pct(p)} de risque`);
}

// ---- 2. station -> arrivals -> connections ---------------------------------------------------

function buildStationChoices() {
  const now = nowS();
  const busy = busiestStations(feed, now, 400, 90);
  byName = new Map();
  for (const [uic] of busy) if (names[uic] && !byName.has(names[uic])) byName.set(names[uic], uic);
  $("stations").replaceChildren(...[...byName.keys()].sort((a, b) => a.localeCompare(b, "fr")).map((n) => el("option", { value: n })));
  show("quick", busy.slice(0, 8).filter(([u]) => names[u]).map(([uic]) =>
    el("button", { type: "button", class: "chip", onclick: () => openStation(uic) }, station(uic))));
}

function openStation(uic, train = null) {
  $("station").value = station(uic);
  const now = nowS();
  const arrivals = arrivalsAt(feed, uic, now, 60);
  show("result");
  if (!arrivals.length) {
    show("arrivals", el("p", { class: "muted" }, `Aucun train n'arrive à ${station(uic)} dans l'heure (dans le flux temps réel).`));
    return;
  }
  show("arrivals",
    el("p", {}, el("strong", {}, `Trains arrivant à ${station(uic)}`), el("span", { class: "muted" }, " · touchez le vôtre")),
    el("ul", { class: "list" }, arrivals.map((a) =>
      el("li", { class: `item clickable${a.train === train ? " selected" : ""}`, onclick: (ev) => { markSelected(ev.currentTarget); showConnections(uic, a.train); } },
        el("div", { class: "when" }, fmtTime(a.plannedArr)),
        el("div", {}, el("strong", {}, trainLabel(a.category, a.train)), ` de ${station(a.originUic)}`,
          el("div", { class: "muted" }, a.cancelled ? "supprimé" : a.state.hasKnown ? delayText(a.state.knownDelay) : "pas encore parti"))))));
  if (train) showConnections(uic, train);
  $("arrivals").scrollIntoView({ behavior: "smooth", block: "start" });
}

function markSelected(li) {
  for (const x of li.parentElement.children) x.classList.remove("selected");
  li.classList.add("selected");
}

function showConnections(uic, train) {
  const now = nowS();
  const r = connections(feed, train, uic, now, spec);
  if (!r) return show("result", el("p", { class: "warn" }, "Arrêt introuvable pour ce train."));
  const lead = Math.round(r.minutesToArrival);
  const intro = el("p", {},
    el("strong", {}, `${trainLabel(r.stopA.category, train)} → ${station(uic)}`),
    ` : arrivée prévue ${fmtTime(r.plannedArr)}`,
    r.stateA.hasKnown ? `, ${delayText(r.stateA.knownDelay)} actuellement` : ", pas encore parti",
    lead >= 0 ? ` (dans ${lead} min).` : " (déjà arrivé).");
  const notes = lead > 60 ? [el("p", { class: "muted" }, "Plus de 60 min avant l'arrivée : estimation moins précise.")] : [];
  if (!r.connections.length) {
    return show("result", intro, ...notes, el("p", { class: "muted" },
      "Aucune correspondance de 5 à 30 min dans le flux temps réel pour l'instant (seuls les trains partant dans l'heure y figurent)."));
  }
  show("result", intro, ...notes,
    el("ul", { class: "list" }, r.connections.map((c) =>
      el("li", { class: "item" },
        el("div", { class: "when" }, fmtTime(c.plannedDep)),
        el("div", {}, el("strong", {}, trainLabel(c.category, c.train)), ` vers ${station(c.destinationUic)}`,
          el("div", { class: "muted" }, `marge prévue ${Math.round(c.gap)} min`,
            c.stateB.hasKnown && c.stateB.knownDelay >= 1 ? ` · ce train a lui-même ${delayText(c.stateB.knownDelay)}` : "",
            c.certain ? ` · ${c.certain}` : "")),
        riskBadge(c.risk)))),
    el("p", { class: "muted" }, "Risque de rater la correspondance en comptant 3 min pour changer de quai, suppressions comprises."));
  $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// ---- 3. by train number (optional) -----------------------------------------------------------

function openTrain(number) {
  const now = nowS();
  const run = prepare(feed).trips.find((t) => t.train === number);
  if (!run) {
    show("arrivals", el("p", { class: "warn" }, `Le train ${number} n'est pas dans le flux temps réel (seuls les trains en circulation ou partant dans l'heure y sont).`));
    return show("result");
  }
  const state = runState(run.stops, run.stops.length, null, now);
  const upcoming = run.stops.filter((s, i) => i > 0 && (s.actual ?? s.planned ?? 0) >= now - 300);
  show("result");
  show("arrivals",
    el("p", {}, el("strong", {}, trainLabel(run.stops[0]?.category, number)),
      ` ${station(run.stops[0]?.uic)} → ${station(run.stops[run.stops.length - 1]?.uic)} · `,
      run.cancelled ? "supprimé" : state.hasKnown ? delayText(state.knownDelay) : "pas encore parti"),
    el("p", { class: "muted" }, "Où changez-vous de train ?"),
    el("div", { class: "chips" }, upcoming.map((s) =>
      el("button", { type: "button", class: "chip", onclick: () => showConnections(s.uic, number) },
        `${station(s.uic)} · ${fmtTime(s.plannedArr ?? s.planned)}`))));
}

// ---- wiring ----------------------------------------------------------------------------------

function renderModelInfo() {
  const h = spec.held_out;
  const parts = Object.entries(h.by_question_time).map(([k, v]) =>
    `${k} avant l'arrivée : ${Math.round(100 * v.brier_gain_vs_margin_rule)} % plus précis que la seule marge`);
  show("model-info", `Modèle réentraîné chaque nuit sur ${spec.pairs.toLocaleString("fr-FR")} correspondances réelles (${spec.data_days[0]} → ${spec.data_days[1]}), vérifié sur des jours qu'il n'avait pas vus : ${parts.join(" ; ")}.`);
}

async function refresh() {
  try {
    await loadFeed(true);
    buildStationChoices();
    highlights();
  } catch (e) {
    show("status", el("span", { class: "high" }, `Erreur : ${e.message}`));
  }
}

async function init() {
  try {
    const [m, s] = await Promise.all([fetch("model/connection.json"), fetch("geo/stations.json")]);
    if (!m.ok) throw new Error("modèle pas encore publié");
    spec = await m.json();
    names = s.ok ? await s.json() : {};
    renderModelInfo();
  } catch (e) {
    return show("status", `Démo indisponible pour l'instant : ${e.message}.`);
  }
  $("station-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const uic = byName.get($("station").value.trim());
    if (uic) openStation(uic);
    else show("arrivals", el("p", { class: "warn" }, "Choisissez une gare dans la liste proposée."));
  });
  $("station").addEventListener("change", () => {
    const uic = byName.get($("station").value.trim());
    if (uic) openStation(uic);
  });
  $("train-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const n = $("train").value.replace(/\D/g, "");
    if (n) openTrain(n);
  });
  await refresh();
}

init();
