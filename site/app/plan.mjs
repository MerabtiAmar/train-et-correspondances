// Journey planning on the planned timetable (geo/timetable-*.json), with live overlay and the
// risk of each connection. No DOM: shared by ui.mjs and the tests.
import { parisClock, predict, prepare, runState } from "./core.mjs";

export const MIN_GAP = 5; // minutes, as in training
export const MAX_GAP = 60;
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

/** Searchable stations: those with trains in the timetable, weighted by traffic. */
export function stationIndex(stations, tt) {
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
  return out.sort((a, b) => b.weight - a.weight);
}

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
    if (s.lat == null) continue;
    const d = (s.lat - lat) ** 2 + ((s.lon - lon) * k) ** 2;
    if (d < bestD) [best, bestD] = [s, d];
  }
  return best && { ...best, km: Math.sqrt(bestD) * 111 };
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

export function loadTimetable(tt) {
  const trips = tt.trips.map(([train, cat, flat], id) => {
    const stops = [];
    for (let i = 0; i < flat.length; i += 3) stops.push({ uic: tt.stations[flat[i]], arr: flat[i + 1], dep: flat[i + 2] });
    return { id, train, category: tt.cats[cat], stops };
  });
  const byUic = new Map();
  for (const t of trips) t.stops.forEach((s, k) => {
    if (!byUic.has(s.uic)) byUic.set(s.uic, []);
    byUic.get(s.uic).push([t, k]);
  });
  const depOf = ([t, k]) => (t.stops[k].dep >= 0 ? t.stops[k].dep : t.stops[k].arr);
  for (const list of byUic.values()) list.sort((a, b) => depOf(a) - depOf(b));
  return { date: tt.date, midnight: parisMidnight(tt.date), trips, byUic };
}

const depMin = (s) => (s.dep >= 0 ? s.dep : s.arr);
const arrMin = (s) => (s.arr >= 0 ? s.arr : s.dep);

function lastIndexOf(trip, uic, after) {
  for (let j = trip.stops.length - 1; j > after; j--) if (trip.stops[j].uic === uic) return j;
  return -1;
}

/** Journeys from -> to leaving at or after `afterMin` (minutes since the day's midnight):
 *  direct or with one change of 5-60 min. Pareto-filtered (no journey leaving earlier and
 *  arriving later than another), sorted by departure. */
export function plan(tl, from, to, afterMin, limit = 6) {
  if (from === to) return [];
  const found = [];
  for (const [t1, k] of tl.byUic.get(from) ?? []) {
    const dep = depMin(t1.stops[k]);
    if (dep < afterMin || dep > afterMin + WINDOW_MIN || t1.stops[k].dep < 0) continue;
    const jd = lastIndexOf(t1, to, k);
    if (jd > 0) {
      found.push({ dep, arr: arrMin(t1.stops[jd]), legs: [{ trip: t1, from: k, to: jd }] });
      continue; // a direct train beats changing off it
    }
    for (let m = k + 1; m < t1.stops.length; m++) {
      const x = t1.stops[m];
      if (x.uic === from || x.arr < 0) continue;
      for (const [t2, n] of tl.byUic.get(x.uic) ?? []) {
        if (t2 === t1 || t2.train === t1.train || t2.stops[n].dep < 0) continue;
        const gap = t2.stops[n].dep - x.arr;
        if (gap < MIN_GAP) continue;
        if (gap > MAX_GAP) break; // sorted by departure
        const j = lastIndexOf(t2, to, n);
        if (j < 0) continue;
        found.push({ dep, arr: arrMin(t2.stops[j]), gap, legs: [{ trip: t1, from: k, to: m }, { trip: t2, from: n, to: j }] });
      }
    }
  }
  // best per departure: earliest arrival, then fewer changes, then the longest connection
  const byDep = new Map();
  for (const j of found) {
    const key = `${j.dep}|${j.legs[0].trip.train}`;
    const cur = byDep.get(key);
    const better = !cur || j.arr < cur.arr || (j.arr === cur.arr && (j.legs.length < cur.legs.length || (j.gap ?? 0) > (cur.gap ?? 0)));
    if (better) byDep.set(key, j);
  }
  const list = [...byDep.values()].sort((a, b) => a.dep - b.dep || a.arr - b.arr);
  const kept = list.filter((j) => !list.some((o) => o !== j && o.dep >= j.dep && o.arr <= j.arr && (o.dep > j.dep || o.arr < j.arr)));
  return kept.slice(0, limit);
}

// ---- risk ----------------------------------------------------------------------------------

/** Booking-time miss rate for a planned gap after a given arriving category (observed rates). */
export function rateRisk(rates, category, gap) {
  const g = Math.min(Math.max(Math.round(gap), rates.gaps[0]), rates.gaps[rates.gaps.length - 1]);
  const row = rates.rates[category] ?? rates.rates["*"];
  return row[g - rates.gaps[0]] ?? rates.rates["*"][g - rates.gaps[0]];
}

function liveRun(feed, train, uic) {
  if (!feed) return null;
  for (const t of prepare(feed).trips) {
    if (t.train !== train) continue;
    const k = t.stops.findIndex((s) => s.uic === uic);
    if (k >= 0) return { run: t, k };
  }
  return null;
}

/** Risk of one planned connection (train A arriving at `uic`, train B leaving it).
 *  Live model when A reaches `uic` within the next 60 min and is in the feed; otherwise the
 *  observed rate for that gap. Known cancellations give certainty. */
export function connectionRisk(ctx, legA, legB, now) {
  const { feed, spec, rates, timetable: tl } = ctx;
  const a = legA.trip;
  const b = legB.trip;
  const uic = a.stops[legA.to].uic;
  const plannedArr = tl.midnight + 60 * arrMin(a.stops[legA.to]);
  const plannedDep = tl.midnight + 60 * depMin(b.stops[legB.from]);
  const gap = (plannedDep - plannedArr) / 60;
  const liveA = liveRun(feed, a.train, uic);
  const liveB = liveRun(feed, b.train, uic);
  const out = { uic, gap, plannedArr, plannedDep, liveA: null, liveB: null, source: "history", certain: null };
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
    };
    return { ...out, source: "live", risk: predict(spec, spec.features.map((k) => f[k])).calibrated };
  }
  return { ...out, risk: rateRisk(rates, a.category, gap) };
}

/** Add each connection's risk and the journey's reliability (connections independent). */
export function assess(ctx, journey, now) {
  const connections = [];
  for (let i = 0; i + 1 < journey.legs.length; i++) connections.push(connectionRisk(ctx, journey.legs[i], journey.legs[i + 1], now));
  const reliability = connections.reduce((p, c) => p * (1 - c.risk), 1);
  return { ...journey, connections, reliability };
}

/** "raté environ 1 fois sur 6" style wording; natural frequencies read better than percentages. */
export function riskWords(p) {
  if (p >= 0.999) return "impossible";
  if (p < 0.04) return "très rarement ratée";
  if (p > 0.5) return `probablement ratée (${Math.round(100 * p)} %)`;
  return `ratée environ 1 fois sur ${Math.round(1 / p)}`;
}

export function reliabilityLabel(r) {
  if (r >= 0.9) return ["Fiable", "low"];
  if (r >= 0.75) return ["Assez fiable", "mid"];
  if (r >= 0.5) return ["Risqué", "high"];
  return ["Très risqué", "high"];
}
