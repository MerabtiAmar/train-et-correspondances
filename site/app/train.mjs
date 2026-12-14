// Page per train (site/train.html), without DOM: shared by trainpage.mjs and the tests.
// Its runs in the published timetables (geo/timetable-YYYYMMDD.json), and how it ended each of the
// last archived days: model/recent/<train mod shards>.json, {train: [v, ...]} from
// punctuality.json's recent.first on, v = minutes late at its terminus (>= 0), -1 cancelled,
// -2 stopped before its terminus, null not seen (tc/learn/punctuality.py).

/** "6201", " n° 6201 ", "TGV 06201" -> "6201"; no number, or 7 digits and more (the e-ticket
 *  number has 9) -> null. */
export function trainNumberOf(text) {
  const m = String(text ?? "").match(/\d+/);
  return m && m[0].length <= 6 ? String(Number(m[0])) : null;
}

/** Runs of `train` in one timetable file: [{train, category, day, stops: [{uic, arr, dep}]}],
 *  minutes from the service day's midnight (Paris), -1 = none. */
export function runsOf(tt, train) {
  const out = [];
  for (const [t, cat, flat] of tt?.trips ?? []) {
    if (t !== train) continue;
    const stops = [];
    for (let i = 0; i < flat.length; i += 3) stops.push({ uic: tt.stations[flat[i]], arr: flat[i + 1], dep: flat[i + 2] });
    out.push({ train: t, category: tt.cats[cat], day: tt.date, stops });
  }
  return out;
}

/** "20261215" -> the two days after it, same format. */
export function nextDays(yyyymmdd, n = 2) {
  const t = Date.UTC(+yyyymmdd.slice(0, 4), +yyyymmdd.slice(4, 6) - 1, +yyyymmdd.slice(6, 8));
  return Array.from({ length: n }, (_, k) => new Date(t + (k + 1) * 86400000).toISOString().slice(0, 10).replaceAll("-", ""));
}

const dayFmt = new Intl.DateTimeFormat("fr-FR", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
/** "2026-11-17" or "20261117" -> "mar. 17 nov." */
export function dayText(day) {
  const d = day.replaceAll("-", "");
  return dayFmt.format(new Date(Date.UTC(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8))));
}

/** Class of a day, the delay dots of dom.mjs: "ok" à l'heure (< 5 min), "late" petit retard
 *  (5 to 14 min), "bad" gros retard (15 min or more), "x" supprimé (or stopped before its
 *  terminus), null not seen. */
export const dayClass = (v) => (v == null ? null : v < 0 ? "x" : v < 5 ? "ok" : v < 15 ? "late" : "bad");

/** What happened that day, shown when its mark is touched. */
export function dayOutcome(v) {
  if (v == null) return "pas vu (ne circulait pas, ou absent du flux SNCF)";
  if (v === -1) return "supprimé";
  if (v === -2) return "supprimé avant son terminus";
  if (v < 5) return "à l'heure";
  return `${v < 15 ? "petit" : "gros"} retard : ${v} min à l'arrivée`;
}

/** [{date: "2026-11-17", v}] for each archived day, oldest first; null for an unknown train. */
export function recentOf(meta, shard, train) {
  const values = shard?.[train];
  const first = meta?.recent?.first;
  if (!values || !first) return null;
  const t = Date.parse(`${first}T00:00:00Z`);
  return values.map((v, k) => ({ date: new Date(t + k * 86400000).toISOString().slice(0, 10), v }));
}

/** Days seen and how many fell in each class. */
export function recentCounts(days) {
  const c = { seen: 0, ok: 0, late: 0, bad: 0, x: 0 };
  for (const { v } of days) {
    const k = dayClass(v);
    if (k == null) continue;
    c.seen += 1;
    c[k] += 1;
  }
  return c;
}

const times = (n) => (n === 1 ? "1 fois" : `${n} fois`);

/** "Vu 20 jours sur 27 : à l'heure 15 fois, petit retard 3 fois, gros retard 1 fois, supprimé 1 fois." */
export function recentSentence(days) {
  const c = recentCounts(days);
  if (!c.seen) return days.length > 1 ? `Pas vu ces ${days.length} derniers jours.` : "Pas vu ce jour-là.";
  const parts = [["à l'heure", c.ok], ["petit retard", c.late], ["gros retard", c.bad], ["supprimé", c.x]]
    .filter(([, n]) => n > 0).map(([label, n]) => `${label} ${times(n)}`);
  return `Vu ${c.seen} jour${c.seen > 1 ? "s" : ""} sur ${days.length} : ${parts.join(", ")}.`;
}

/** Planned minutes of a stop: departure at the origin, arrival elsewhere. */
export const depOf = (s) => (s.dep >= 0 ? s.dep : s.arr);
export const arrOf = (s) => (s.arr >= 0 ? s.arr : s.dep);

/** Where the run of the feed (core.prepare) stands at `now` (epoch s): cancelled, its next stop
 *  with the delay expected there, or arrived (last stop served and its delay). */
export function liveSummary(run, now) {
  if (!run) return null;
  if (run.cancelled) return { kind: "cancelled" };
  const stops = run.stops.filter((s) => s.uic && !s.skipped);
  const next = stops.find((s) => s.actual != null && s.actual > now);
  if (next) return { kind: "running", uic: next.uic, delay: next.delayMin ?? 0, first: next === stops[0] };
  const last = stops.findLast((s) => s.delayMin != null);
  return last ? { kind: "arrived", uic: last.uic, delay: last.delayMin } : null;
}

/** Live state of each stop of a run of the feed (core.prepare): uic -> {delay} or {skipped}. */
export function liveStops(run) {
  const out = new Map();
  for (const s of run?.stops ?? []) {
    if (!s.uic) continue;
    if (s.skipped) out.set(s.uic, { skipped: true });
    else if (s.delayMin != null) out.set(s.uic, { delay: s.delayMin });
  }
  return out;
}
