// Punctuality of a train at a station, from the files of tc/learn/punctuality.py:
// model/punctuality.json (meta: shard count, fallback per train category, held-out scores) and
// model/punctuality/<train mod shards>.json: {train: {uic: [n, p1..p5]}} (per mille of the delay
// classes 5-15, 15-30, 30-60, >= 60 min and cancelled; on time, < 5 min, is the rest).
// Words and figures follow docs/DESIGN.md: à l'heure (< 5 min), petit retard (5 to 14 min),
// gros retard (15 min or more), supprimé; shares as natural frequencies out of 10.

export const shardOf = (meta, train) => Number(train) % meta.shards;

const fromPerMille = (row) => {
  const p = row.map((v) => v / 1000);
  return [Math.max(0, 1 - p.reduce((s, v) => s + v, 0)), ...p];
};

/** {n, p: [on time, 5-15, 15-30, 30-60, >= 60, cancelled], from} of `train` arriving at `uic`:
 *  from its own history ("train", n passages observed; few passages lean on the same line at the
 *  same station), else the average of its category ("category"), else null. */
export function lookup(meta, shards, train, uic, category) {
  if (!meta) return null;
  const row = shards?.[shardOf(meta, train)]?.[train]?.[uic];
  if (row) return { n: row[0], p: fromPerMille(row.slice(1)), from: "train" };
  const cat = meta.by_category?.[category];
  return cat ? { n: 0, p: fromPerMille(cat), from: "category" } : null;
}

/** The traveller's four classes: ok (< 5 min), late (5 to 14 min), bad (15 min or more), x
 *  (cancelled). */
export function shares(d) {
  const [ok, late5, l15, l30, l60, cancelled] = d.p;
  return { ok, late: late5, bad: l15 + l30 + l60, x: cancelled };
}

/** Out of 10 trains, largest remainders: {ok, late, bad, x} summing to 10 (the dots). */
export function tenths(d) {
  const s = shares(d);
  const keys = ["ok", "late", "bad", "x"];
  const raw = keys.map((k) => 10 * s[k]);
  const out = raw.map(Math.floor);
  const order = raw.map((v, i) => [v - out[i], i]).sort((a, b) => b[0] - a[0]);
  const missing = 10 - out.reduce((a, b) => a + b, 0);
  for (let k = 0; k < missing; k++) out[order[k][1]] += 1;
  return Object.fromEntries(keys.map((k, i) => [k, out[i]]));
}

const NICE = [10, 12, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200];
/** 1 / p rounded to a number people say: 1 / 0.043 -> 25, 1 / 0.015 -> 75. */
export const oneIn = (p) => NICE.reduce((best, n) => (Math.abs(Math.log(n * p)) < Math.abs(Math.log(best * p)) ? n : best), NICE[0]);

/** A share in words: 0.68 -> "7 fois sur 10", 0.04 -> "rarement (1 fois sur 25)",
 *  0.97 -> "presque toujours", 0.002 -> "très rarement". */
export function freq(p) {
  if (p >= 0.95) return "presque toujours";
  if (p >= 0.095) return `${Math.round(10 * p)} fois sur 10`;
  if (p >= 0.004) return `rarement (1 fois sur ${oneIn(p)})`;
  return "très rarement";
}

/** One line under a direct journey or a stop: "à l'heure 7 fois sur 10 · gros retard ou
 *  supprimé 2 fois sur 10" (second part only when it happens at least 1 time in 10). */
export function punctLine(d) {
  const s = shares(d);
  const worst = s.bad + s.x;
  return `à l'heure ${freq(s.ok)}${worst >= 0.095 ? ` · gros retard ou supprimé ${freq(worst)}` : ""}`;
}

// "2 petits retards", "2 gros retards": every word agrees, words ending in s or x stay as they are
const plural = (n, words) => `${n} ${n > 1 ? words.split(" ").map((w) => (/[sx]$/.test(w) ? w : `${w}s`)).join(" ") : words}`;

/** Caption of the dots: "Sur 10 arrivées à Metz : 7 à l'heure, 1 petit retard, 2 gros retards."
 *  plus cancellations too rare for a dot. */
export function punctSentence(d, station) {
  const t = tenths(d);
  const s = shares(d);
  const parts = [`${t.ok} à l'heure`, t.late && plural(t.late, "petit retard"), t.bad && plural(t.bad, "gros retard"), t.x && plural(t.x, "suppression")].filter(Boolean);
  const rare = !t.x && s.x >= 0.004 ? ` Suppressions : ${freq(s.x)}.` : "";
  return `Sur 10 arrivées${station ? ` à ${station}` : ""} : ${parts.join(", ")}.${rare}`;
}

/** Where the numbers come from. */
export function punctBasis(d) {
  if (d.from !== "train") return "Pas encore d'historique pour ce train : moyenne des trains du même type.";
  return d.n >= 10 ? `D'après ses ${d.n} derniers passages, ces 4 dernières semaines.` : `Seulement ${d.n} passage${d.n > 1 ? "s" : ""} observé${d.n > 1 ? "s" : ""} : complété par les autres trains de la ligne à cette gare.`;
}
