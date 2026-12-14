// Journey planning on the planned timetable (geo/timetable-*.json), with live overlay and the
// risk of each connection. No DOM: shared by ui.mjs and the tests.
import { CANCEL_MISS, tripAlerts } from "./alerts.mjs";
import { alertFeatures, parisClock, predict, prepare, runState } from "./core.mjs";
import { oneIn } from "./punctuality.mjs";

export const MIN_GAP = 5; // minutes, as in training
const WINDOW_MIN = 240; // first departures considered after the requested time

// ---- stations ------------------------------------------------------------------------------

export function normalize(s) {
  return (s || "")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .replace(/\bste\b/g, "sainte")
    .replace(/\bst\b/g, "saint")
    .trim();
}

/** Searchable stations: those with trains in the timetable, weighted by traffic, then the
 *  Île-de-France stations without SNCF train (geo/idf-stations.json rows: metro, RER, tram). */
export function stationIndex(stations, tt, areas = []) {
  const weight = new Map();
  for (const [, , flat] of tt.trips) for (let i = 0; i < flat.length; i += 3) {
    const uic = tt.stations[flat[i]];
    weight.set(uic, (weight.get(uic) ?? 0) + 1);
  }
  const out = [];
  for (const [uic, w] of weight) {
    const [name, lat, lon] = stations[uic] ?? [`Gare ${uic}`, null, null];
    out.push({ uic, name, lat, lon, weight: w, norm: normalize(name), words: normalize(name).split(" ") });
  }
  out.push(...cities(out));
  for (const [id, name, lat, lon, lines, calls] of areas) {
    // calls of metro / RER / tram a day, scaled to rank next to SNCF trains a day
    out.push({ uic: id, name, lat, lon, weight: Math.round(calls / 10), lines, idf: true, norm: normalize(name), words: normalize(name).split(" ") });
  }
  return out.sort((a, b) => b.weight - a.weight);
}

const CITY_KM = 15; // stations named after a city and this close to its busiest one belong to it

/** City part of a station name: "Paris Gare de Lyon Hall 1 - 2" -> "Paris", "Le Creusot TGV" ->
 *  "Le Creusot", "Mâcon - Loché TGV" -> "Mâcon", "Nice-Ville" -> "Nice",
 *  "Saint-Gervais-les-Bains-Le Fayet" -> "Saint-Gervais-les-Bains". */
export function cityOf(name) {
  const words = name.replace(/-Ville\b/, " Ville").replace(/-(Le|La|Les) /, " $1 ").split(" ").filter(Boolean);
  return /^(le|la|les)$/i.test(words[0]) && words.length > 1 ? `${words[0]} ${words[1]}` : words[0];
}

/** "All stations" entries: stations whose name starts with the same city, within 15 km of the
 *  busiest one (Paris: its 8 terminals; Avignon: Centre and TGV; not Valence d'Agen nor the
 *  airport of Lyon), when there are at least two. Searched as one place: the planner then picks
 *  the station that suits the journey. */
function cities(stations) {
  const groups = new Map(); // city -> its stations
  const longer = new Map(); // "clermont" -> stations of "clermont ferrand", "clermont de l oise"...
  const push = (map, key, s) => (map.has(key) ? map.get(key).push(s) : map.set(key, [s]));
  for (const s of stations) {
    if (s.lat == null) continue;
    const key = normalize(cityOf(s.name));
    push(groups, key, s);
    const words = key.split(" ");
    for (let i = 1; i < words.length; i++) push(longer, words.slice(0, i).join(" "), s);
  }
  const heaviest = (list) => list.reduce((a, b) => (b.weight > a.weight ? b : a));
  const out = [];
  const merged = new Set();
  for (const key of [...groups.keys()].sort((a, b) => a.length - b.length)) {
    if (merged.has(key)) continue;
    const list = groups.get(key);
    const main = heaviest(list);
    // "Clermont la Pardieu" and "Clermont la Rotonde" are in Clermont-Ferrand
    const more = (longer.get(key) ?? []).filter((s) => haversineKm(main, s) <= CITY_KM);
    more.forEach((s) => merged.add(normalize(cityOf(s.name))));
    const near = [...list.filter((s) => haversineKm(main, s) <= CITY_KM), ...more].sort((a, b) => b.weight - a.weight);
    if (near.length < 2) continue;
    const top = heaviest(near);
    const name = cityOf(top.name);
    const norm = normalize(name);
    out.push({
      uic: `@${norm}`, name, city: true, uics: near.map((s) => s.uic), lat: top.lat, lon: top.lon,
      weight: near.reduce((a, s) => a + s.weight, 0), norm, words: norm.split(" "),
    });
  }
  return out;
}

/** Stations of a searched place: a city's stations (busiest first), or the station itself. */
export const uicsOf = (place) => (place.city ? place.uics : [place.uic]);

/** Up to `limit` stations whose words start with every word typed (accents, case, St/Saint ignored). */
export function searchStations(index, query, limit = 8) {
  const q = normalize(query).split(" ").filter(Boolean);
  if (!q.length) return [];
  const hits = [];
  for (const s of index) {
    if (!q.every((t) => s.words.some((w) => w.startsWith(t)))) continue;
    const starts = s.norm.startsWith(q.join(" ")) ? 1 : 0;
    hits.push([starts, s]);
    if (hits.length > 200) break;
  }
  return hits.sort((a, b) => b[0] - a[0] || b[1].weight - a[1].weight).slice(0, limit).map(([, s]) => s);
}

export function nearestStation(index, lat, lon) {
  let best = null;
  let bestD = Infinity;
  const k = Math.cos((lat * Math.PI) / 180);
  for (const s of index) {
    if (s.lat == null || s.city) continue;
    const d = (s.lat - lat) ** 2 + ((s.lon - lon) * k) ** 2;
    if (d < bestD) [best, bestD] = [s, d];
  }
  return best && { ...best, km: Math.sqrt(bestD) * 111 };
}

// ---- changing stations ---------------------------------------------------------------------

const WALK_KM = 0.7; // stations this close: change on foot
const PARIS_KM = 8; // Paris terminals: change by metro or RER

function haversineKm(a, b) {
  const r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2
    + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}

/** uic -> [[uic2, minutes, mode]]: changing station on foot when less than 700 m apart
 *  (8 min + 12 min/km), and across Île-de-France by metro / RER / Transilien / tram with the
 *  nightly hour-by-hour times of `idf` (geo/idf-YYYYMMDD.json; minutes is then an array of 24,
 *  null = not offered that hour). Without `idf`, a rough rule links Paris terminals
 *  (25 min + 4 min/km). */
export function stationTransfers(stations, idf = null) {
  const list = Object.entries(stations)
    .filter(([, v]) => v[1] != null && v[2] != null)
    .map(([uic, [name, lat, lon]]) => ({ uic, paris: name.startsWith("Paris "), lat, lon }))
    .sort((a, b) => a.lat - b.lat);
  const out = new Map();
  const add = (a, b, min, mode) => {
    if (!out.has(a)) out.set(a, []);
    out.get(a).push([b, min, mode]);
  };
  for (let i = 0; i < list.length; i++) {
    const a = list[i];
    for (let j = i + 1; j < list.length && list[j].lat - a.lat <= PARIS_KM / 111; j++) {
      const b = list[j];
      const km = haversineKm(a, b);
      const link = km <= WALK_KM ? [Math.round(8 + 12 * km), "à pied"]
        : !idf && a.paris && b.paris && km <= PARIS_KM ? [Math.round(25 + 4 * km), "en métro"] : null;
      if (!link) continue;
      add(a.uic, b.uic, ...link);
      add(b.uic, a.uic, ...link);
    }
  }
  for (const [i, j, mode, hours] of idf?.links ?? []) add(idf.stations[i], idf.stations[j], hours, mode);
  return out;
}

/** 24 hourly minutes from geo/idf-access-*.json ("!" = not offered that hour). */
export function decodeHours(text) {
  return [...text].map((c) => (c === "!" ? null : c.charCodeAt(0) - 35));
}

/** Station changes between the given Île-de-France stations (no SNCF train) and the main SNCF
 *  stations of Île-de-France, both ways: [[from, to, hourly minutes, mode]]. */
export function accessLinks(access, ids) {
  const want = new Set(ids);
  const out = [];
  for (const [a, h, m, s] of access.to) {
    if (want.has(access.areas[a])) out.push([access.areas[a], access.hubs[h], decodeHours(s), access.modes[m]]);
  }
  for (const [h, a, m, s] of access.from) {
    if (want.has(access.areas[a])) out.push([access.hubs[h], access.areas[a], decodeHours(s), access.modes[m]]);
  }
  return out;
}

/** A copy of the timetable with extra station changes (the cached one is left as is). */
export function withLinks(tl, links) {
  if (!links.length) return tl;
  const transfers = new Map(tl.transfers);
  for (const [a, b, minutes, mode] of links) transfers.set(a, [...(transfers.get(a) ?? []), [b, minutes, mode]]);
  return { ...tl, transfers };
}

// ---- timetable -----------------------------------------------------------------------------

/** Epoch seconds of 00:00 Europe/Paris on a YYYYMMDD day. */
export function parisMidnight(yyyymmdd) {
  const y = +yyyymmdd.slice(0, 4);
  const m = +yyyymmdd.slice(4, 6) - 1;
  const d = +yyyymmdd.slice(6, 8);
  const noonUtc = Date.UTC(y, m, d, 12) / 1000;
  const offsetMin = Math.round((parisClock(noonUtc).hour - 12) * 60); // +60 in winter, +120 in summer
  return Date.UTC(y, m, d) / 1000 - offsetMin * 60;
}

const depOf = ([t, k]) => (t.stops[k].dep >= 0 ? t.stops[k].dep : t.stops[k].arr);

/** uic -> [[trip, stop index]], sorted by departure time. */
function indexByStation(trips) {
  const byUic = new Map();
  for (const t of trips) t.stops.forEach((s, k) => {
    if (!byUic.has(s.uic)) byUic.set(s.uic, []);
    byUic.get(s.uic).push([t, k]);
  });
  for (const list of byUic.values()) list.sort((a, b) => depOf(a) - depOf(b));
  return byUic;
}

export function loadTimetable(tt, transfers = new Map()) {
  const trips = tt.trips.map(([train, cat, flat], id) => {
    const stops = [];
    for (let i = 0; i < flat.length; i += 3) stops.push({ uic: tt.stations[flat[i]], arr: flat[i + 1], dep: flat[i + 2] });
    return { id, train, category: tt.cats[cat], stops, day: tt.date };
  });
  return { date: tt.date, midnight: parisMidnight(tt.date), trips, byUic: indexByStation(trips), transfers };
}

/** Today's timetable followed by the next day's (times shifted by 24 h): journeys past midnight. */
export function combineTimetables(today, next) {
  const shift = (m) => (m >= 0 ? m + 1440 : -1);
  const later = next.trips.map((t, i) => ({
    ...t, id: today.trips.length + i, stops: t.stops.map((s) => ({ uic: s.uic, arr: shift(s.arr), dep: shift(s.dep) })),
  }));
  const trips = [...today.trips, ...later];
  return { date: today.date, midnight: today.midnight, trips, byUic: indexByStation(trips), transfers: today.transfers };
}

const depMin = (s) => (s.dep >= 0 ? s.dep : s.arr);
const arrMin = (s) => (s.arr >= 0 ? s.arr : s.dep);

// Safety net only: on the real timetable nothing new is found beyond 6 trains (5 changes),
// and rounds stop by themselves once no station is reached earlier.
export const MAX_TRIPS = 8;
const MAX_WAIT = 240; // longest wait at a change, minutes
const CHANGE_COST = 20; // each change counts as 20 more minutes when choosing between options

function lowerBound(list, minute) {
  let lo = 0;
  let hi = list.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (depOf(list[mid]) < minute) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Minutes of a station change at time `at`: fixed, or by hour (null: not offered then). */
export const minutesAt = (minutes, at) => (typeof minutes === "number" ? minutes : minutes[Math.floor(at / 60) % 24] ?? null);

/** RAPTOR rounds after boarding `first` at stop k0: the earliest arrival at `to` with 1, 2, ...
 *  trains. Each round only boards trains from stations reached earlier than ever before, by
 *  train or by changing station on foot / by metro just after; a journey may end with such a
 *  change (e.g. RER to the airport). `targets`: the stations of the destination (several for a
 *  city), the first reached wins; `origins` (the searched stations) are never reached again. */
function raptorFrom(tl, first, k0, targets, maxTrips, origins = []) {
  const best = new Map(); // uic -> earliest arrival so far, any round
  best.set(first.stops[k0].uic, depMin(first.stops[k0])); // never come back to the origin
  for (const o of origins) best.set(o, depMin(first.stops[k0]));
  const bestTo = () => Math.min(...[...targets].map((t) => best.get(t) ?? Infinity));
  // earliest label at a target among those reached this round
  const atTarget = (reached) => [...reached].filter(([u]) => targets.has(u)).map(([, l]) => l)
    .reduce((b, l) => (!b || l.arr < b.arr ? l : b), null);
  const results = [];
  let roundBest = null; // best label at a target found in the current round
  const walkOn = (reached) => {
    for (const [uic, lab] of [...reached]) {
      if (targets.has(uic)) continue;
      for (const [v, minutes, mode] of tl.transfers?.get(uic) ?? []) {
        const min = minutesAt(minutes, lab.arr);
        if (min == null) continue;
        const a = lab.arr + min;
        if (a >= bestTo() || a >= (best.get(v) ?? Infinity)) continue;
        best.set(v, a);
        const label = { arr: a, trip: lab.trip, walk: { min, mode }, at: v, prev: lab };
        if (targets.has(v)) roundBest = label;
        else reached.set(v, label);
      }
    }
  };
  let marked = new Map(); // uic -> label reached in the previous round
  for (let j = k0 + 1; j < first.stops.length; j++) {
    const s = first.stops[j];
    const a = arrMin(s);
    if (a < 0 || a >= (best.get(s.uic) ?? Infinity)) continue;
    best.set(s.uic, a);
    marked.set(s.uic, { arr: a, trip: first, from: k0, to: j, prev: null });
  }
  roundBest = atTarget(marked);
  walkOn(marked);
  if (roundBest) results.push(roundBest);
  for (let round = 2; round <= maxTrips && marked.size; round++) {
    const board = new Map(); // trip -> earliest boarding { k, prev }
    for (const [uic, lab] of marked) {
      if (targets.has(uic)) continue;
      const list = tl.byUic.get(uic) ?? [];
      for (let x = lowerBound(list, lab.arr + MIN_GAP); x < list.length; x++) {
        const [t, k] = list[x];
        const d = t.stops[k].dep;
        if (d > lab.arr + MAX_WAIT) break;
        if (d < 0 || k >= t.stops.length - 1 || t === lab.trip || t.train === lab.trip.train) continue;
        const cur = board.get(t);
        if (!cur || k < cur.k) board.set(t, { k, prev: lab });
      }
    }
    const next = new Map();
    const bestSoFar = bestTo();
    for (const [t, { k, prev }] of board) {
      for (let j = k + 1; j < t.stops.length; j++) {
        const s = t.stops[j];
        const a = arrMin(s);
        if (a < 0 || a >= bestSoFar || a >= (best.get(s.uic) ?? Infinity)) continue;
        best.set(s.uic, a);
        next.set(s.uic, { arr: a, trip: t, from: k, to: j, prev });
      }
    }
    roundBest = atTarget(next);
    walkOn(next);
    if (roundBest) results.push(roundBest);
    marked = next;
  }
  const order = [...targets]; // a city's stations, busiest first
  return results.map((lab) => {
    const legs = [];
    let endWalk = null;
    let arr = lab.arr;
    for (let l = lab; l; l = l.prev) {
      if (!l.walk) legs.unshift({ trip: l.trip, from: l.from, to: l.to });
      else if (!legs.length) endWalk = { ...l.walk, from: l.prev.trip.stops[l.prev.to].uic, to: l.at };
      else legs[0].walk = l.walk; // changing station before boarding legs[0]
    }
    const last = legs[legs.length - 1];
    if (!endWalk && order.length > 1) {
      // the last train goes on to a busier station of the city (Nice-Ville after Saint-Augustin): get off there
      const rank = (j) => order.indexOf(last.trip.stops[j].uic);
      for (let j = last.to + 1; j < last.trip.stops.length; j++) {
        if (rank(j) >= 0 && rank(j) < rank(last.to) && arrMin(last.trip.stops[j]) >= 0) last.to = j;
      }
      arr = arrMin(last.trip.stops[last.to]);
    }
    const gaps = legs.slice(1).map((leg, i) =>
      depMin(leg.trip.stops[leg.from]) - arrMin(legs[i].trip.stops[legs[i].to]) - (leg.walk?.min ?? 0));
    return { dep: depMin(first.stops[k0]), arr, legs, gaps, gap: gaps[0] ?? null, endWalk };
  });
}

const asSet = (x) => new Set(typeof x === "string" ? [x] : x);

/** Journeys from -> to leaving at or after `afterMin` (minutes since the timetable's midnight).
 *  `from` and `to` are a station or a list of stations (a city: any of them will do).
 *  - no train at all when the two stations are linked by a station change (metro, RER, on foot);
 *  - otherwise up to `maxTrips` trains, changes of at least 5 min, possibly starting by changing
 *    station (leave early enough to arrive 5 min before the train) or ending with one.
 *  For each first train the option with the lowest arrival + 20 min per change is kept (fewer
 *  changes on ties); then journeys beaten on departure, arrival and number of changes at once, or
 *  longer than 1.5 x the fastest + 1 h, or slower than going straight by metro / RER, are dropped. */
export function plan(tl, from, to, afterMin, limit = 6, maxTrips = MAX_TRIPS) {
  const origins = asSet(from);
  const targets = asSet(to);
  if ([...origins].some((u) => targets.has(u))) return [];
  const found = [];
  const across = []; // station changes from an origin straight to a target
  const changes = new Map(); // other station reached by a change from an origin -> the shortest one
  const minutesNow = (c) => minutesAt(c.minutes, afterMin) ?? Infinity;
  for (const o of origins) {
    for (const [v, minutes, mode] of tl.transfers?.get(o) ?? []) {
      const c = { minutes, mode, from: o };
      if (targets.has(v)) across.push({ ...c, to: v });
      else if (!origins.has(v) && (!changes.has(v) || minutesNow(c) < minutesNow(changes.get(v)))) changes.set(v, c);
    }
  }
  for (const c of across) {
    const min = minutesAt(c.minutes, afterMin);
    if (min != null) found.push({ dep: afterMin, arr: afterMin + min, legs: [], gaps: [], gap: null, crossing: { min, mode: c.mode, from: c.from, to: c.to } });
  }
  const cost = (o) => o.arr + CHANGE_COST * Math.max(o.legs.length - 1, 0);
  const starts = [...[...origins].map((u) => [u, null]), ...changes];
  const fromOrder = [...origins]; // a city's stations, busiest first
  const rankFrom = (u) => fromOrder.indexOf(u);
  for (const [uic, change] of starts) {
    for (const [t, k] of tl.byUic.get(uic) ?? []) {
      const d = t.stops[k].dep;
      if (d < 0 || k >= t.stops.length - 1) continue;
      let leave = d;
      let startWalk = null;
      // a city: the train also calls at a busier station of it (Marseille Saint-Charles before Blancarde)
      if (!change && t.stops.some((s) => origins.has(s.uic) && rankFrom(s.uic) < rankFrom(uic))) continue;
      if (change) {
        // a train also calling at the origin is better boarded there
        if (t.stops.some((s) => origins.has(s.uic))) continue;
        const m1 = minutesAt(change.minutes, d);
        const m2 = m1 == null ? null : minutesAt(change.minutes, d - m1 - MIN_GAP);
        if (m1 == null || m2 == null) continue;
        const min = Math.max(m1, m2);
        leave = d - min - MIN_GAP;
        startWalk = { min, mode: change.mode, from: change.from, to: uic };
      }
      if (leave < afterMin || leave > afterMin + WINDOW_MIN) continue;
      const options = raptorFrom(tl, t, k, targets, maxTrips, origins);
      if (!options.length) continue;
      // options come by number of trains: strict < keeps the simpler one on ties
      const pick = options.reduce((b, o) => (cost(o) < cost(b) ? o : b));
      found.push(startWalk ? { ...pick, dep: leave, startWalk } : pick);
    }
  }
  const beats = (o, j) => o.dep >= j.dep && o.arr <= j.arr && o.legs.length <= j.legs.length
    && (o.dep > j.dep || o.arr < j.arr || o.legs.length < j.legs.length);
  // metro / RER / walk between the two stations runs all the time: a journey by train that is not
  // faster than it at the same time of day is a detour
  const detour = (j) => j.legs.length > 0 && across.some((c) => {
    const m = minutesAt(c.minutes, j.dep);
    return m != null && j.arr - j.dep >= m;
  });
  const kept = found.filter((j) => !detour(j) && !found.some((o) => o !== j && beats(o, j)));
  // identical timings (two trains leaving together): keep the one with fewer changes
  const unique = new Map();
  for (const j of kept.sort((a, b) => a.dep - b.dep || a.arr - b.arr || a.legs.length - b.legs.length)) {
    const key = `${j.dep}|${j.arr}`;
    if (!unique.has(key)) unique.set(key, j);
  }
  // much slower than the fastest option: noise (e.g. 8 h by regional trains instead of 3 h)
  const list = [...unique.values()];
  const fastest = Math.min(...list.map((j) => j.arr - j.dep));
  return list.filter((j) => j.arr - j.dep <= 1.5 * fastest + 60).slice(0, limit);
}

/** If connection `i` of `journey` is missed (the next train has left without you): the journey
 *  reaching `to` (a station or a city's stations) earliest from that train's station, leaving
 *  after its departure (fewer changes on ties); null when there is none within the search window. */
export function missedPlan(tl, journey, i, to) {
  const leg = journey.legs[i + 1];
  const at = leg.trip.stops[leg.from];
  const options = plan(tl, at.uic, to, depMin(at) + 1, 6);
  if (!options.length) return null;
  return options.reduce((b, o) => (o.arr < b.arr || (o.arr === b.arr && o.legs.length < b.legs.length) ? o : b));
}

/** Minutes lost on average through missed connections of an assessed journey: for each one, the
 *  chance to miss it (the earlier ones made) x the delay at arrival with its plan B (missedPlan),
 *  4 h when there is none (then `atLeast`). */
export function expectedLoss(journey, plans) {
  let made = 1;
  const parts = journey.connections.map((c, i) => {
    const lost = plans[i] ? Math.max(plans[i].arr - journey.arr, 0) : 240;
    const part = made * c.risk * lost;
    made *= 1 - c.risk;
    return part;
  });
  return { total: parts.reduce((a, b) => a + b, 0), parts, atLeast: plans.some((p) => !p) };
}

// ---- risk ----------------------------------------------------------------------------------

/** Booking-time miss rate for a planned gap after a given arriving category (observed rates). */
export function rateRisk(rates, category, gap) {
  const g = Math.min(Math.max(Math.round(gap), rates.gaps[0]), rates.gaps[rates.gaps.length - 1]);
  const row = rates.rates[category] ?? rates.rates["*"];
  return row[g - rates.gaps[0]] ?? rates.rates["*"][g - rates.gaps[0]];
}

/** Features of the booking-time model (tc.learn.plan_model) for connection legA -> legB, from
 *  the timetable and the rates exported with the model (null when a rate is unknown). */
export function planFeatures(model, legA, legB, gap, plannedArr) {
  const a = legA.trip;
  const b = legB.trip;
  const sa = a.stops[legA.to];
  const sb = b.stops[legB.from];
  const { hour, weekday } = parisClock(plannedArr);
  const [lo, hi] = model.gap_range;
  const rate = (name, key) => model.rates[name][key] ?? null;
  return {
    gap: Math.min(Math.max(gap, lo), hi), hour, weekday,
    run_a: arrMin(sa) - depMin(a.stops[0]), run_b: depMin(sb) - depMin(b.stops[0]),
    station: rate("station", sa.uic), train_a: rate("train_a", a.train), train_b: rate("train_b", b.train),
    cat_a: rate("cat_a", a.category), cat_b: rate("cat_b", b.category),
  };
}

/** Booking-time miss probability from the planned-connection model (model/plan.json, trained
 *  nightly); null when the model is missing or not published by its gate (the rate table
 *  applies then). */
export function planRisk(model, legA, legB, gap, plannedArr) {
  if (!model?.enabled) return null;
  const f = planFeatures(model, legA, legB, gap, plannedArr);
  return predict(model, model.features.map((k) => f[k])).calibrated;
}

/** The feed's run of `train` calling at `uic` around the planned time `expected` (epoch s).
 *  The train number alone is not enough: the same number runs every day. */
export function liveRun(feed, train, uic, expected, now) {
  if (!feed) return null;
  for (const t of prepare(feed).trips) {
    if (t.train !== train) continue;
    const k = t.stops.findIndex((s) => s.uic === uic);
    if (k < 0) continue;
    const p = t.stops[k].planned;
    const near = p != null ? Math.abs(p - expected) <= 1800 : Math.abs(expected - now) <= 6 * 3600;
    if (near) return { run: t, k };
  }
  return null;
}

/** Risk of one planned connection (train A arriving at `uic`, train B leaving it).
 *  Live model when A reaches `uic` within the next 60 min and is in the feed; otherwise the
 *  booking-time model (ctx.plan) when published, else the observed rate for that gap. Known
 *  cancellations give certainty; an SNCF alert announcing A or B cancelled (ctx.alerts) raises
 *  the risk to at least CANCEL_MISS. */
export function connectionRisk(ctx, legA, legB, now) {
  const out = baseConnectionRisk(ctx, legA, legB, now);
  // an SNCF alert announcing train A or B cancelled: 2 connections in 3 are missed then. The
  // same-day model learnt the alerts itself (alert_* features): its answer stands.
  const learnt = out.source === "live" && ctx.spec?.features?.includes("alert_cancel_a");
  const cancelled = [legA.trip, legB.trip].some((t) => tripAlerts(ctx.alerts, t).some((a) => a.kind === "suppression"));
  if (cancelled && !learnt && !out.certain && out.risk < CANCEL_MISS) return { ...out, source: "alert", risk: CANCEL_MISS };
  return out;
}

function baseConnectionRisk(ctx, legA, legB, now) {
  const { feed, spec, rates, timetable: tl } = ctx;
  const a = legA.trip;
  const b = legB.trip;
  const uic = a.stops[legA.to].uic;
  const toUic = b.stops[legB.from].uic; // another station when changing on foot / by metro
  const plannedArr = tl.midnight + 60 * arrMin(a.stops[legA.to]);
  const plannedDep = tl.midnight + 60 * depMin(b.stops[legB.from]);
  const gap = (plannedDep - plannedArr) / 60 - (legB.walk?.min ?? 0); // margin left
  const liveA = liveRun(feed, a.train, uic, plannedArr, now);
  const liveB = liveRun(feed, b.train, toUic, plannedDep, now);
  const out = { uic, toUic, walk: legB.walk ?? null, gap, plannedArr, plannedDep, liveA: null, liveB: null, source: "history", certain: null };
  if (liveA) out.liveA = runState(liveA.run.stops, liveA.k, plannedArr, now);
  if (liveB) out.liveB = runState(liveB.run.stops, liveB.k, plannedDep, now);
  if (liveA && (liveA.run.cancelled || liveA.run.stops[liveA.k].skipped)) out.certain = "votre premier train est supprimé à cet arrêt";
  else if (liveB && (liveB.run.cancelled || liveB.run.stops[liveB.k].skipped)) out.certain = "le train de correspondance est supprimé";
  if (out.certain) return { ...out, risk: 1 };
  const minutesToArrival = (plannedArr - now) / 60;
  if (liveA && minutesToArrival >= 0 && minutesToArrival <= 60 && gap <= 30) {
    const sa = out.liveA;
    const sb = out.liveB ?? { knownDelay: null, skippedSoFar: 0, minutesAhead: null, hasKnown: false };
    const { hour, weekday } = parisClock(plannedArr);
    const f = {
      minutes_to_arrival: minutesToArrival, gap,
      slack_now: gap - spec.transfer_min - (sa.knownDelay ?? 0) + Math.max(sb.knownDelay ?? 0, 0),
      known_delay_a: sa.knownDelay, minutes_ahead_a: sa.minutesAhead, skipped_so_far_a: sa.skippedSoFar,
      has_known_a: sa.hasKnown ? 1 : 0, known_delay_b: sb.knownDelay, minutes_ahead_b: sb.minutesAhead,
      skipped_so_far_b: sb.skippedSoFar, has_known_b: sb.hasKnown ? 1 : 0, hour, weekday,
      ...alertFeatures(ctx.alerts, a.train, a.day, b.train, b.day),
    };
    return { ...out, source: "live", risk: predict(spec, spec.features.map((k) => f[k])).calibrated };
  }
  const planned = planRisk(ctx.plan, legA, legB, gap, plannedArr);
  if (planned != null) return { ...out, source: "model", risk: planned };
  return { ...out, risk: rateRisk(rates, a.category, gap) };
}

/** Add each connection's risk and the journey's reliability (connections independent). */
export function assess(ctx, journey, now) {
  const connections = [];
  for (let i = 0; i + 1 < journey.legs.length; i++) connections.push(connectionRisk(ctx, journey.legs[i], journey.legs[i + 1], now));
  const reliability = connections.reduce((p, c) => p * (1 - c.risk), 1);
  return { ...journey, connections, reliability };
}

/** Risk of missing a connection in words (docs/DESIGN.md): natural frequencies out of 10, or
 *  "1 fois sur N" for rare misses: 0.18 -> "ratée 2 fois sur 10", 0.06 -> "ratée 1 fois sur 15". */
export function riskWords(p) {
  if (p >= 0.999) return "impossible";
  if (p < 0.02) return "très rarement ratée";
  if (p > 0.5) return `probablement ratée (${Math.round(10 * p)} fois sur 10)`;
  if (p >= 0.095) return `ratée ${Math.round(10 * p)} fois sur 10`;
  return `ratée 1 fois sur ${oneIn(p)}`;
}

/** [label, tone] of a chance `r` to make the connections; tones are the status classes of
 *  style.css: Fiable (risk < 10 %), Assez fiable (10 to 25 %), Risqué beyond. */
export function reliabilityLabel(r) {
  if (r >= 0.9) return ["Fiable", "ok"];
  if (r >= 0.75) return ["Assez fiable", "late"];
  if (r >= 0.5) return ["Risqué", "bad"];
  return ["Très risqué", "bad"];
}
