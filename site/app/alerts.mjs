// SNCF service alerts on the trains of a journey (docs/experiments/2026-12-11-alerts.md).
// Alerts name trains by their commercial number (trip ids like "OCESN13151F") and only exist on
// the day of travel. No DOM: shared by ui.mjs, plan.mjs and the tests.

import { trainNumber } from "./core.mjs";

/** Kinds, first match wins (same keywords as the analysis). `severe`: worth a flag on the journey. */
export const ALERT_KINDS = [
  { key: "suppression", label: "Train supprimé", severe: true,
    rx: /supprim|ne circule pas|n'est pas assur|ne sera pas assur|annul|ne pourra pas circuler|ne permet pas d'assurer/ },
  { key: "greve", label: "Grève", severe: true, rx: /grève|greve|mouvement social/ },
  { key: "travaux", label: "Travaux", severe: true, rx: /travaux|chantier/ },
  { key: "car", label: "Remplacé par autocar", severe: true, rx: /autocar|\bcars?\b|bus de substitution|remplac[ée] par/ },
  { key: "parcours", label: "Parcours modifié", severe: true,
    // "limité à Lyon" (not "places limitées")
    rx: /terminus|gare d'origine|limit[ée]+ (?:à|a) |ne desservira|ne dessert|desserte|arrêt .{0,20}supprim|modifi/ },
  { key: "retard", label: "Retard", severe: true, rx: /retard/ },
  { key: "incident", label: "Incident", severe: true,
    rx: /incident|panne|défaillance|accident|obstacle|intempér|personne|heurt|malaise|signalisation|ralenti|sécurité/ },
  { key: "info", label: "Information", severe: false, rx: /places|voiture|rame|composition|hors-quai|accès|affluence|réservation/ },
];
const OTHER = { key: "autre", label: "Information", severe: false };

/** Share of connections missed when train A or B is announced cancelled before the journey starts
 *  (67.6-72.0 % over 2026-11-17 .. 12-10): the risk shown is at least this. */
export const CANCEL_MISS = 0.68;

/** Header + description as plain text (the description is HTML). */
export function alertText(a) {
  const strip = (s) => (s ?? "").replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
  const header = strip(a.header);
  const description = strip(a.description);
  const generic = /^(plus d'information|information)\s*:?$/i.test(header);
  return [generic ? "" : header, description].filter(Boolean).join(" — ");
}

/** The text the kinds are read from, as tc/learn/alert_features.py alert_text(): header +
 *  description with HTML tags replaced by spaces, lower case. */
export const kindText = (a) => `${a.header ?? ""} ${(a.description ?? "").replace(/<[^>]+>/g, " ")}`.toLowerCase();

export function alertKind(a) {
  const text = kindText(a);
  return ALERT_KINDS.find((k) => k.rx.test(text)) ?? OTHER;
}

/** Largest "N min" of a delay alert ("des retards de 15 à 30 minutes" -> 30), at most 180. */
export function announcedDelay(a, kind = alertKind(a).key) {
  if (kind !== "retard") return null;
  const numbers = [...kindText(a).matchAll(/(\d{1,3})\s?(?:minutes?|mn|min)\b/g)].map((m) => Number(m[1]));
  return numbers.length ? Math.min(Math.max(...numbers), 180) : null;
}

const parisDay = (epoch) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date(epoch * 1000)).replaceAll("-", "");

/** "train|YYYYMMDD" -> alerts, the day being the Paris date of the alert's start (else the feed's). */
export function indexAlerts(feed) {
  const index = new Map();
  for (const a of feed?.alerts ?? []) {
    const start = a.periods.find((p) => p.start)?.start ?? feed.timestamp;
    const day = parisDay(start);
    const kind = alertKind(a);
    const item = { id: a.id, kind: kind.key, label: kind.label, severe: kind.severe, text: alertText(a), start, delayMin: announcedDelay(a, kind.key) };
    for (const train of new Set(a.tripIds.map(trainNumber).filter(Boolean))) {
      const key = `${train}|${day}`;
      if (!index.has(key)) index.set(key, []);
      if (!index.get(key).some((x) => x.id === item.id)) index.get(key).push(item);
    }
  }
  const rank = (item) => {
    const i = ALERT_KINDS.findIndex((k) => k.key === item.kind);
    return i < 0 ? ALERT_KINDS.length : i;
  };
  for (const list of index.values()) list.sort((x, y) => rank(x) - rank(y)); // most serious first
  return index;
}

/** Alerts about this trip of the timetable (its train number, on its service day). */
export function tripAlerts(index, trip) {
  if (!index || !trip?.day) return [];
  return index.get(`${trip.train}|${trip.day}`) ?? [];
}
