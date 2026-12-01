import { connections, decodeFeed, enrich, runState } from "./core.mjs";

const FEED_URL = "https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-trip-updates";
const FEED_MAX_AGE_S = 90;
const $ = (id) => document.getElementById(id);
const hhmm = new Intl.DateTimeFormat("fr-FR", { timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit" });
const fmtTime = (s) => (s == null ? "?" : hhmm.format(new Date(s * 1000)));
const pct = (p) => `${Math.round(100 * p)} %`;

let spec = null;
let names = {};
let feed = null;
let feedAt = 0;
let chosen = null; // { train, uic }

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null) node.append(c instanceof Node ? c : String(c));
  return node;
}
const station = (uic) => names[uic] ?? `gare ${uic}`;
const delayText = (d) => (d == null ? "retard inconnu" : d >= 1 ? `+${Math.round(d)} min` : d <= -1 ? `${Math.round(d)} min` : "à l'heure");
const show = (id, ...nodes) => $(id).replaceChildren(...nodes);

async function loadFeed(force = false) {
  const now = Date.now() / 1000;
  if (!force && feed && now - feedAt < FEED_MAX_AGE_S) return feed;
  show("status", "Chargement des trains en circulation (environ 1,5 Mo)…");
  const res = await fetch(FEED_URL, { cache: "no-store" });
  if (!res.ok) throw new Error(`flux SNCF indisponible (HTTP ${res.status})`);
  feed = decodeFeed(await res.arrayBuffer());
  feedAt = now;
  show("status", `Données temps réel SNCF du ${fmtTime(feed.timestamp)} — ${feed.trips.length} trains en circulation ou au départ dans l'heure.`);
  return feed;
}

function riskClass(p) {
  return p >= 0.4 ? "high" : p >= 0.15 ? "mid" : "low";
}

function renderStops(train) {
  const now = Date.now() / 1000;
  const runs = feed.trips.map(enrich).filter((t) => t.train === train);
  if (!runs.length) {
    show("stops", el("p", { class: "warn" },
      `Le train ${train} n'est pas dans le flux temps réel. Le flux SNCF ne contient que les trains en circulation ou qui partent dans l'heure : réessayez plus près du départ.`));
    show("result");
    return;
  }
  const run = runs[0];
  const state = runState(run.stops, run.stops.length, null, now);
  const first = run.stops[0];
  const last = run.stops[run.stops.length - 1];
  const head = el("p", {},
    el("strong", {}, `${first.category ?? "Train"} ${train}`),
    ` — ${station(first.uic)} → ${station(last.uic)}. `,
    run.cancelled ? el("span", { class: "high" }, "Train supprimé.") :
      state.hasKnown ? `Retard actuel : ${delayText(state.knownDelay)}.` : "Pas encore parti.");
  const upcoming = run.stops.filter((s, i) => i > 0 && (s.actual ?? s.planned ?? 0) >= now - 300);
  const buttons = upcoming.map((s) =>
    el("button", { type: "button", class: "chip", onclick: () => { chosen = { train, uic: s.uic }; renderConnections(); } },
      `${station(s.uic)} · ${fmtTime(s.plannedArr ?? s.planned)}`, s.delayMin >= 1 ? ` (+${Math.round(s.delayMin)})` : ""));
  show("stops", head, el("p", { class: "muted" }, "Où changez-vous de train ?"), el("div", { class: "chips" }, buttons));
  show("result");
}

function renderConnections() {
  const now = Date.now() / 1000;
  const r = connections(feed, chosen.train, chosen.uic, now, spec);
  if (!r) {
    show("result", el("p", { class: "warn" }, "Arrêt introuvable pour ce train."));
    return;
  }
  const lead = Math.round(r.minutesToArrival);
  const intro = el("p", {},
    `Arrivée prévue à ${station(r.uic)} à ${fmtTime(r.plannedArr)}`,
    r.stateA.hasKnown ? ` — votre train a actuellement ${delayText(r.stateA.knownDelay)}` : " — votre train n'est pas encore parti",
    lead >= 0 ? `, dans ${lead} min.` : ", déjà arrivé.");
  const notes = [];
  if (lead > 60) notes.push(el("p", { class: "muted" }, "Plus de 60 min avant l'arrivée : estimation moins précise (le modèle est entraîné de 1 à 60 min avant)."));
  if (!r.connections.length) {
    show("result", intro, ...notes, el("p", { class: "muted" },
      "Aucune correspondance de 5 à 30 min dans le flux temps réel pour l'instant (seuls les trains partant dans l'heure y figurent)."));
    return;
  }
  const rows = r.connections.map((c) =>
    el("li", { class: "conn" },
      el("div", { class: "when" }, fmtTime(c.plannedDep)),
      el("div", { class: "what" },
        el("strong", {}, `${c.category ?? "Train"} ${c.train}`), ` vers ${station(c.destinationUic)}`,
        el("div", { class: "muted" }, `marge prévue ${Math.round(c.gap)} min`,
          c.stateB.hasKnown && c.stateB.knownDelay >= 1 ? ` · ce train a lui-même ${delayText(c.stateB.knownDelay)}` : "",
          c.certain ? ` · ${c.certain}` : "")),
      el("div", { class: `risk ${riskClass(c.risk)}` },
        el("span", { class: "bar" }, el("span", { style: `width:${Math.max(3, Math.round(100 * c.risk))}%` })),
        `${pct(c.risk)} de risque`)));
  show("result", intro, ...notes, el("ul", { class: "conns" }, rows),
    el("p", { class: "muted" }, "Risque = probabilité de rater la correspondance en comptant 3 min pour changer de quai, suppressions comprises."));
}

function renderModelInfo() {
  const h = spec.held_out;
  const parts = Object.entries(h.by_question_time).map(([k, v]) =>
    `${k} avant : ${Math.round(100 * v.brier_gain_vs_margin_rule)} % plus précis que la seule marge (calibration à ${(100 * v.ece).toFixed(1)} points près)`);
  show("model-info", el("p", {},
    `Modèle entraîné chaque nuit sur ${spec.pairs.toLocaleString("fr-FR")} correspondances réelles (${spec.data_days[0]} → ${spec.data_days[1]}). `,
    `Vérifié sur des jours qu'il n'avait pas vus (${h.days[0]} → ${h.days[1]}) : ${parts.join(" ; ")}.`));
}

async function onSearch(ev) {
  ev.preventDefault();
  const train = $("train").value.trim().replace(/\D/g, "");
  if (!train) return;
  $("go").disabled = true;
  try {
    await loadFeed();
    renderStops(train);
  } catch (e) {
    show("status", el("span", { class: "high" }, `Erreur : ${e.message}`));
  } finally {
    $("go").disabled = false;
  }
}

async function init() {
  try {
    const [m, s] = await Promise.all([fetch("model/connection.json"), fetch("geo/stations.json")]);
    if (!m.ok) throw new Error("modèle pas encore publié");
    spec = await m.json();
    names = s.ok ? await s.json() : {};
    renderModelInfo();
    $("search").addEventListener("submit", onSearch);
    $("go").disabled = false;
  } catch (e) {
    show("status", `Démo indisponible pour l'instant : ${e.message}.`);
  }
}

init();
