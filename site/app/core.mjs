// Shared by the page (ui.mjs) and the tests (tests/js/*.mjs): no DOM, no dependency.
// 1. a minimal GTFS-RT decoder (only the TripUpdate and Alert fields we use);
// 2. the live features of a connection, defined exactly as in tc/learn/sameday.py and
//    tc/learn/connections_sameday.py (only stops already passed at question time are used);
// 3. evaluation of the exported LightGBM trees + isotonic calibration (tc/learn/demo_model.py).

// ---- protobuf ------------------------------------------------------------------------------

class Reader {
  constructor(bytes) {
    this.b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    this.p = 0;
  }
  eof() {
    return this.p >= this.b.length;
  }
  // { lo: low 32 bits (unsigned), num: value as a Number (exact below 2^53) }
  varint() {
    let lo = 0;
    let num = 0;
    let shift = 0;
    let byte;
    do {
      byte = this.b[this.p++];
      const part = byte & 0x7f;
      if (shift < 32) lo = (lo | (part << shift)) >>> 0;
      num += part * 2 ** shift;
      shift += 7;
    } while (byte & 0x80);
    return { lo, num };
  }
  bytes() {
    const n = this.varint().num;
    const out = this.b.subarray(this.p, this.p + n);
    this.p += n;
    return out;
  }
  skip(wire) {
    if (wire === 0) this.varint();
    else if (wire === 1) this.p += 8;
    else if (wire === 2) this.bytes();
    else if (wire === 5) this.p += 4;
    else throw new Error(`unsupported protobuf wire type ${wire}`);
  }
  *fields() {
    while (!this.eof()) {
      const key = this.varint().lo;
      yield [key >>> 3, key & 7];
    }
  }
}

// SNCF GTFS-RT feeds (transport.data.gouv.fr proxy, CORS open): trip updates and service alerts.
export const FEED_URL = "https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-trip-updates";
export const ALERTS_URL = "https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-service-alerts";

const utf8 = new TextDecoder();
export const TRIP_CANCELED = 3;
export const STOP_SKIPPED = 1;

function stopTimeEvent(bytes) {
  const r = new Reader(bytes);
  const e = { delay: null, time: null };
  for (const [f, w] of r.fields()) {
    if (f === 1 && w === 0) e.delay = r.varint().lo | 0; // int32, may be negative
    else if (f === 2 && w === 0) e.time = r.varint().num;
    else r.skip(w);
  }
  return e;
}

function stopTimeUpdate(bytes) {
  const r = new Reader(bytes);
  const s = { seq: null, stopId: null, rel: 0, arrDelay: null, arrTime: null, depDelay: null, depTime: null };
  for (const [f, w] of r.fields()) {
    if (f === 1 && w === 0) s.seq = r.varint().lo;
    else if (f === 2 && w === 2) ({ delay: s.arrDelay, time: s.arrTime } = stopTimeEvent(r.bytes()));
    else if (f === 3 && w === 2) ({ delay: s.depDelay, time: s.depTime } = stopTimeEvent(r.bytes()));
    else if (f === 4 && w === 2) s.stopId = utf8.decode(r.bytes());
    else if (f === 5 && w === 0) s.rel = r.varint().lo;
    else r.skip(w);
  }
  return s;
}

function tripDescriptor(bytes, trip) {
  const r = new Reader(bytes);
  for (const [f, w] of r.fields()) {
    if (f === 1 && w === 2) trip.tripId = utf8.decode(r.bytes());
    else if (f === 3 && w === 2) trip.startDate = utf8.decode(r.bytes());
    else if (f === 4 && w === 0) trip.rel = r.varint().lo;
    else r.skip(w);
  }
}

function tripUpdate(bytes) {
  const r = new Reader(bytes);
  const trip = { tripId: null, startDate: null, rel: 0, stops: [] };
  for (const [f, w] of r.fields()) {
    if (f === 1 && w === 2) tripDescriptor(r.bytes(), trip);
    else if (f === 2 && w === 2) trip.stops.push(stopTimeUpdate(r.bytes()));
    else r.skip(w);
  }
  return trip;
}

/** French translation if present, else the first one (tc/ingest/parse_alerts.py french_text). */
function translated(bytes) {
  const r = new Reader(bytes);
  let first = null;
  for (const [f, w] of r.fields()) {
    if (f !== 1 || w !== 2) { r.skip(w); continue; }
    const t = new Reader(r.bytes());
    let text = null;
    let lang = "";
    for (const [tf, tw] of t.fields()) {
      if (tf === 1 && tw === 2) text = utf8.decode(t.bytes());
      else if (tf === 2 && tw === 2) lang = utf8.decode(t.bytes());
      else t.skip(tw);
    }
    if (lang.toLowerCase().startsWith("fr")) return text || null;
    if (first === null) first = text || null;
  }
  return first;
}

/** Service alert: active periods (epoch s), trip ids of its informed entities, texts. */
function serviceAlert(bytes, id) {
  const r = new Reader(bytes);
  const a = { id, periods: [], tripIds: [], header: null, description: null };
  for (const [f, w] of r.fields()) {
    if (f === 1 && w === 2) {
      const t = new Reader(r.bytes());
      const period = { start: null, end: null };
      for (const [tf, tw] of t.fields()) {
        if (tf === 1 && tw === 0) period.start = t.varint().num;
        else if (tf === 2 && tw === 0) period.end = t.varint().num;
        else t.skip(tw);
      }
      a.periods.push(period);
    } else if (f === 5 && w === 2) {
      const e = new Reader(r.bytes());
      for (const [ef, ew] of e.fields()) {
        if (ef === 4 && ew === 2) {
          const trip = {};
          tripDescriptor(e.bytes(), trip);
          if (trip.tripId) a.tripIds.push(trip.tripId);
        } else e.skip(ew);
      }
    } else if (f === 10 && w === 2) a.header = translated(r.bytes());
    else if (f === 11 && w === 2) a.description = translated(r.bytes());
    else r.skip(w);
  }
  return a;
}

export function decodeFeed(buffer) {
  const r = new Reader(buffer);
  const feed = { timestamp: 0, trips: [], alerts: [] };
  for (const [f, w] of r.fields()) {
    if (f === 1 && w === 2) {
      const h = new Reader(r.bytes());
      for (const [hf, hw] of h.fields()) {
        if (hf === 3 && hw === 0) feed.timestamp = h.varint().num;
        else h.skip(hw);
      }
    } else if (f === 2 && w === 2) {
      const e = new Reader(r.bytes());
      let id = null;
      for (const [ef, ew] of e.fields()) {
        if (ef === 1 && ew === 2) id = utf8.decode(e.bytes());
        else if (ef === 3 && ew === 2) feed.trips.push(tripUpdate(e.bytes()));
        else if (ef === 5 && ew === 2) feed.alerts.push(serviceAlert(e.bytes(), id));
        else e.skip(ew);
      }
    } else r.skip(w);
  }
  return feed;
}

// ---- trips and stops -----------------------------------------------------------------------

export const TRIP_ADDED = 1;
export const trainNumber = (tripId) => (tripId || "").match(/^OCE[A-Z]+?(\d+)/)?.[1] ?? null;
const PUBLISHED_ID = /^OCE[A-Z]+?\d+[A-Z][^:]*:[^:]+:FR:Line::/;

/** Same scope as training (tc.learn.table.booking_horizon + connections.is_train): trains of the
 *  published plan only, no coaches, no trips added in real time, no short ids. */
export function isPublishedTrain(trip) {
  if (trip.rel === TRIP_ADDED || !PUBLISHED_ID.test(trip.tripId || "")) return false;
  const cat = categoryOf(trip.stops[0]?.stopId) ?? "";
  return !cat.startsWith("Car") && !cat.startsWith("Navette");
}
export const uicOf = (stopId) => (stopId || "").match(/(\d{8})$/)?.[1] ?? null;
export const categoryOf = (stopId) => (stopId || "").match(/^StopPoint:OCE(.*)-\d{8}$/)?.[1] ?? null;

const minus = (a, b) => (a == null || b == null ? null : a - b);

/** Stops with planned / actual times (epoch s) and delays (min), sorted by planned time. */
export function enrich(trip) {
  const cancelled = trip.rel === TRIP_CANCELED;
  const stops = trip.stops.map((s) => {
    const plannedArr = minus(s.arrTime, s.arrDelay);
    const plannedDep = minus(s.depTime, s.depDelay);
    const delaySec = s.arrDelay ?? s.depDelay;
    return {
      ...s,
      uic: uicOf(s.stopId),
      category: categoryOf(s.stopId),
      plannedArr,
      plannedDep,
      planned: plannedArr ?? plannedDep,
      actual: s.arrTime ?? s.depTime,
      delayMin: delaySec == null ? null : delaySec / 60,
      skipped: cancelled || s.rel === STOP_SKIPPED,
    };
  });
  // Keep feed order for stops without any time (cancelled trips), otherwise planned order.
  if (stops.every((s) => s.planned != null)) stops.sort((a, b) => a.planned - b.planned);
  return { ...trip, train: trainNumber(trip.tripId), cancelled, stops };
}

/** State of a run at time `now` from its stops ranked before `rank` (tc.learn.sameday.state_at).
 *  A stop counts once passed: actual time <= now, or planned time <= now if it was skipped. */
export function runState(stops, rank, targetPlanned, now) {
  let last = -1;
  let skipped = 0;
  for (let j = 0; j < rank; j++) {
    const s = stops[j];
    const tPass = s.skipped ? s.planned : s.actual;
    if (tPass == null || tPass > now) continue;
    last = j;
    if (s.skipped) skipped += 1;
  }
  if (last < 0) return { knownDelay: null, skippedSoFar: 0, minutesAhead: null, hasKnown: false };
  const s = stops[last];
  return {
    knownDelay: s.skipped ? null : s.delayMin,
    skippedSoFar: skipped,
    minutesAhead: minus(targetPlanned, s.planned) == null ? null : Math.trunc((targetPlanned - s.planned) / 60),
    hasKnown: true,
  };
}

const WEEKDAY = { Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6, Sun: 7 };
const parisParts = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/Paris", hour: "2-digit", minute: "2-digit", weekday: "short", hourCycle: "h23",
});

export function parisClock(epochSec) {
  const parts = Object.fromEntries(parisParts.formatToParts(new Date(epochSec * 1000)).map((p) => [p.type, p.value]));
  return { hour: Number(parts.hour) + Number(parts.minute) / 60, weekday: WEEKDAY[parts.weekday] };
}

/** Connections from train A at station `uic`: departures 5-30 min after A's planned arrival. */
const prepared = new WeakMap();

/** Enriched trips + index uic -> [trip, stop index], computed once per decoded feed. */
export function prepare(feed) {
  let p = prepared.get(feed);
  if (p) return p;
  const trips = feed.trips.map(enrich);
  const byUic = new Map();
  for (const t of trips) {
    t.published = isPublishedTrain(t);
    t.stops.forEach((s, i) => {
      if (!s.uic) return;
      if (!byUic.has(s.uic)) byUic.set(s.uic, []);
      byUic.get(s.uic).push([t, i]);
    });
  }
  p = { trips, byUic };
  prepared.set(feed, p);
  return p;
}

const arrivalTime = (s) => s.plannedArr ?? s.planned;

/** Trains of the published plan arriving at `uic` (not their origin) within the next
 *  `horizonMin` minutes (or arrived in the last 5), with their current state. */
export function arrivalsAt(feed, uic, now, horizonMin = 60) {
  const out = [];
  for (const [t, i] of prepare(feed).byUic.get(uic) ?? []) {
    if (i === 0 || !t.published || !t.train) continue;
    const at = arrivalTime(t.stops[i]);
    if (at == null || at < now - 300 || at > now + horizonMin * 60) continue;
    out.push({
      train: t.train, tripId: t.tripId, category: t.stops[i].category ?? categoryOf(t.stops[0]?.stopId),
      originUic: t.stops[0]?.uic, destinationUic: t.stops[t.stops.length - 1]?.uic, plannedArr: at,
      cancelled: t.cancelled || t.stops[i].skipped, state: runState(t.stops, i, at, now),
    });
  }
  return out.sort((a, b) => a.plannedArr - b.plannedArr);
}

/** Stations with the most arrivals of published trains in the next `horizonMin` minutes. */
export function busiestStations(feed, now, limit = 12, horizonMin = 60) {
  const counts = [];
  for (const [uic, entries] of prepare(feed).byUic) {
    let n = 0;
    for (const [t, i] of entries) {
      const at = arrivalTime(t.stops[i]);
      if (i > 0 && t.published && at != null && at >= now && at <= now + horizonMin * 60) n++;
    }
    if (n) counts.push([uic, n]);
  }
  return counts.sort((a, b) => b[1] - a[1]).slice(0, limit);
}

const OTHER_ALERT_KINDS = ["greve", "travaux", "car", "parcours", "incident"];

/** Alert features of a connection (tc/learn/alert_features.py): alerts present in the live feed
 *  on train A and on train B. `index`: indexAlerts() of alerts.mjs ("train|YYYYMMDD" -> alerts). */
export function alertFeatures(index, trainA, dayA, trainB, dayB) {
  const f = {};
  for (const [side, train, day] of [["a", trainA, dayA], ["b", trainB, dayB]]) {
    const list = index && train && day ? index.get(`${train}|${day}`) ?? [] : [];
    const delays = list.map((x) => x.delayMin).filter((v) => v != null);
    f[`alert_cancel_${side}`] = list.some((x) => x.kind === "suppression") ? 1 : 0;
    f[`alert_delay_${side}`] = list.some((x) => x.kind === "retard") ? 1 : 0;
    f[`alert_other_${side}`] = list.some((x) => OTHER_ALERT_KINDS.includes(x.kind)) ? 1 : 0;
    f[`alert_any_${side}`] = list.length ? 1 : 0;
    f[`alert_delay_min_${side}`] = delays.length ? Math.max(...delays) : null;
  }
  return f;
}

export function connections(feed, trainA, uic, now, spec, alerts = null) {
  const entries = prepare(feed).byUic.get(uic) ?? [];
  let best = null;
  for (const [run, k] of entries) {
    if (run.train !== trainA || k === 0) continue;
    const t = arrivalTime(run.stops[k]);
    if (t == null) continue;
    if (!best || Math.abs(t - now) < Math.abs(best.t - now)) best = { run, k, t };
  }
  if (!best) return null;
  const { run: a, k: kA, t: tArr } = best;
  const stopA = a.stops[kA];
  const stateA = runState(a.stops, kA, tArr, now);
  const minutesToArrival = (tArr - now) / 60;
  const { hour, weekday } = parisClock(tArr);
  const out = [];
  for (const [b, kB] of entries) {
    if (b.train === trainA || b.tripId === a.tripId || !b.published) continue;
    if (kB >= b.stops.length - 1) continue;
    const stopB = b.stops[kB];
    const tDep = stopB.plannedDep ?? stopB.planned;
    if (tDep == null) continue;
    const gap = (tDep - tArr) / 60;
    if (gap < 5 || gap > 30) continue;
    const stateB = runState(b.stops, kB, tDep, now);
    const slack = gap - spec.transfer_min - (stateA.knownDelay ?? 0) + Math.max(stateB.knownDelay ?? 0, 0);
    const features = {
      minutes_to_arrival: minutesToArrival, gap, slack_now: slack,
      known_delay_a: stateA.knownDelay, minutes_ahead_a: stateA.minutesAhead,
      skipped_so_far_a: stateA.skippedSoFar, has_known_a: stateA.hasKnown ? 1 : 0,
      known_delay_b: stateB.knownDelay, minutes_ahead_b: stateB.minutesAhead,
      skipped_so_far_b: stateB.skippedSoFar, has_known_b: stateB.hasKnown ? 1 : 0, hour, weekday,
      ...alertFeatures(alerts, a.train, a.startDate, b.train, b.startDate),
    };
    const certain = stopA.skipped ? "votre train ne s'arrête pas / est supprimé" : stopB.skipped ? "correspondance supprimée" : null;
    const p = certain ? { raw: 1, calibrated: 1 } : predict(spec, spec.features.map((f) => features[f]));
    const lastUic = b.stops[b.stops.length - 1]?.uic ?? null;
    out.push({
      train: b.train, category: stopB.category ?? categoryOf(b.stops[0]?.stopId), tripId: b.tripId,
      destinationUic: lastUic, plannedDep: tDep, gap, stateB, features, certain, risk: p.calibrated,
    });
  }
  out.sort((x, y) => x.plannedDep - y.plannedDep);
  return { trainA, uic, plannedArr: tArr, minutesToArrival, stateA, stopA, connections: out };
}

// ---- model ---------------------------------------------------------------------------------

/** Same semantics as LightGBM numerical splits (mirrored in tc.learn.demo_model.tree_value). */
export function evalTree(node, x) {
  while (node.v === undefined) {
    const raw = x[node.f];
    const missing = raw == null || Number.isNaN(raw);
    if ((node.m === "NaN" && missing) || (node.m === "Zero" && (missing || raw === 0))) {
      node = node.d ? node.l : node.r;
    } else {
      node = (missing ? 0 : raw) <= node.t ? node.l : node.r;
    }
  }
  return node.v;
}

function interp(x, xs, ys) {
  if (x <= xs[0]) return ys[0];
  if (x >= xs[xs.length - 1]) return ys[ys.length - 1];
  let lo = 0;
  let hi = xs.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (xs[mid] <= x) lo = mid;
    else hi = mid;
  }
  const span = xs[hi] - xs[lo];
  return span === 0 ? ys[hi] : ys[lo] + ((x - xs[lo]) / span) * (ys[hi] - ys[lo]);
}

/** { raw, calibrated } probability of missing the connection. `x` follows spec.features. */
export function predict(spec, x) {
  let sum = 0;
  for (const tree of spec.trees) sum += evalTree(tree, x);
  const raw = 1 / (1 + Math.exp(-sum));
  return { raw, calibrated: interp(raw, spec.calibration.x, spec.calibration.y) };
}
