// Punctuality of a train at a station, from the files of tc/learn/punctuality.py:
// model/punctuality.json (meta: shard count, fallback per train category, held-out scores) and
// model/punctuality/<train mod shards>.json: {train: {uic: [n, p1..p5]}} (per mille of the delay
// classes 5-15, 15-30, 30-60, >= 60 min and cancelled; on time, < 5 min, is the rest).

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

/** The four shares shown to travellers. */
export function shares(d) {
  const [ok, late5, l15, l30, l60, cancelled] = d.p;
  return { onTime: ok, late5, late15: l15 + l30 + l60, late30: l30 + l60, cancelled };
}

/** 0.83 -> "83 %", 0.004 or 0 -> "< 1 %" (an estimate is never exactly zero). */
export const pctText = (x) => (x < 0.005 ? "< 1 %" : `${Math.round(100 * x)} %`);

/** Short line under a direct journey: "à l'heure 83 % · 15 min+ 8 %" (15 min late or more, or
 *  cancelled). */
export function punctLine(d) {
  const s = shares(d);
  return `à l'heure ${pctText(s.onTime)} · 15 min+ ${pctText(s.late15 + s.cancelled)}`;
}

/** Where the numbers come from. */
export function punctBasis(d) {
  if (d.from !== "train") return "pas d'historique pour ce train : moyenne des trains de la même catégorie";
  return d.n >= 10 ? `d'après ses ${d.n} derniers passages observés` : `peu de passages observés (${d.n}) : estimation complétée par les trains de la même ligne à cette gare`;
}

/** Full sentence (tooltip of a direct journey). */
export function punctSentence(d, station) {
  const s = shares(d);
  const base = punctBasis(d);
  return `Ces 4 dernières semaines, à ${station} : à l'heure (moins de 5 min de retard) ${pctText(s.onTime)}, 5 à 15 min ${pctText(s.late5)}, 15 min ou plus ${pctText(s.late15)}${s.late30 >= 0.005 ? ` (dont 30 min ou plus ${pctText(s.late30)})` : ""}, supprimé ${pctText(s.cancelled)} — ${base}.`;
}
