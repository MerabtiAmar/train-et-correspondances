// Calendar export, built in the browser (nothing leaves it unless the traveller opens the Google
// Calendar link): an iCalendar file (RFC 5545) with one event per train of a journey, or a Google
// Calendar link for the whole journey (Android's Google Calendar app cannot open .ics files).

export const PRODID = "-//Train et Correspondances//Trajets//FR";
const enc = new TextEncoder();

/** Epoch seconds -> "20261215T073000Z" (UTC: no time zone block needed). */
export const icsDate = (epoch) => new Date(epoch * 1000).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");

/** TEXT value: backslash, semicolon, comma and new lines escaped. */
export const icsText = (s) => String(s ?? "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");

/** Lines longer than 75 octets folded (CRLF + space), never inside a UTF-8 character. */
export function foldLine(line) {
  const parts = [];
  let cur = "";
  let size = 0;
  for (const ch of line) {
    const n = enc.encode(ch).length;
    if (size + n > (parts.length ? 74 : 75)) {
      parts.push(cur);
      cur = "";
      size = 0;
    }
    cur += ch;
    size += n;
  }
  parts.push(cur);
  return parts.join("\r\n ");
}

/** VCALENDAR of `events` [{uid, start, end, summary, location, description, url, alarmMin}],
 *  start / end in epoch seconds; `stamp` = creation time (epoch seconds). */
export function calendar(events, stamp) {
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", `PRODID:${PRODID}`, "CALSCALE:GREGORIAN", "METHOD:PUBLISH"];
  for (const e of events) {
    lines.push("BEGIN:VEVENT", `UID:${e.uid}`, `DTSTAMP:${icsDate(stamp)}`, `DTSTART:${icsDate(e.start)}`, `DTEND:${icsDate(e.end)}`,
      `SUMMARY:${icsText(e.summary)}`);
    if (e.location) lines.push(`LOCATION:${icsText(e.location)}`);
    if (e.description) lines.push(`DESCRIPTION:${icsText(e.description)}`);
    if (e.url) lines.push(`URL:${e.url}`);
    if (e.alarmMin) {
      lines.push("BEGIN:VALARM", "ACTION:DISPLAY", `TRIGGER:-PT${e.alarmMin}M`, `DESCRIPTION:${icsText(e.alarmText ?? e.summary)}`, "END:VALARM");
    }
    lines.push("END:VEVENT");
  }
  lines.push("END:VCALENDAR");
  return `${lines.map(foldLine).join("\r\n")}\r\n`;
}

/** Google Calendar "new event" link for one event. */
export function googleLink(e) {
  const q = new URLSearchParams({ action: "TEMPLATE", text: e.summary, dates: `${icsDate(e.start)}/${icsDate(e.end)}`, details: e.description ?? "", location: e.location ?? "", ctz: "Europe/Paris" });
  return `https://calendar.google.com/calendar/render?${q}`;
}

const hhmm = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const depOf = (s) => (s.dep >= 0 ? s.dep : s.arr);
const arrOf = (s) => (s.arr >= 0 ? s.arr : s.dep);
export const NOTE = "Estimation indicative (Train & Correspondances) : vérifiez les informations SNCF avant de partir.";
export const ALARM_MIN = 30;

/** Link to the page of the train of a ride, with the traveller's stations and day. */
export const trainPage = (base, trip, from, to) => `${base}/train?n=${trip.train}&de=${trip.stops[from].uic}&a=${trip.stops[to].uic}&j=${trip.day}`;

/** One event: train `trip` from stop index `from` to `to`, minutes from `midnight` (epoch s). */
export function rideEvent(trip, from, to, midnight, { name, tag, base, extra = [] }) {
  const a = trip.stops[from];
  const b = trip.stops[to];
  const terminus = trip.stops.at(-1).uic;
  const url = trainPage(base, trip, from, to);
  return {
    uid: `${trip.train}-${trip.day}-${a.uic}-${b.uic}@train-correspondances`,
    start: midnight + 60 * depOf(a),
    end: midnight + 60 * arrOf(b),
    summary: `${tag(trip)} ${name(a.uic)} → ${name(b.uic)}`,
    location: `Gare de ${name(a.uic)}`,
    description: [
      `${tag(trip)} : départ ${hhmm(depOf(a))} de ${name(a.uic)}, arrivée ${hhmm(arrOf(b))} à ${name(b.uic)}${terminus !== b.uic ? ` (direction ${name(terminus)})` : ""}.`,
      ...extra,
      `Retards en direct et ponctualité de ce train : ${url}`,
      NOTE,
    ].join("\n"),
    url,
  };
}

/** Events of a journey (plan.mjs): one per train, the connection after each in its description,
 *  an alarm before the first train; `midnight` of the timetable the journey's minutes count from. */
export function journeyEvents(j, midnight, opts) {
  const chance = (c) => Math.round(100 * (1 - c.risk));
  return j.legs.map((leg, i) => {
    const c = j.connections[i];
    const extra = [];
    if (i === 0 && j.startWalk) extra.push(`Avant : rejoindre ${opts.name(j.startWalk.to)} ${j.startWalk.mode} (environ ${j.startWalk.min} min).`);
    if (c) extra.push(`Correspondance à ${opts.name(c.uic)}${c.walk ? ` (changement de gare ${c.walk.mode}, environ ${c.walk.min} min)` : ""} : ${Math.round(c.gap)} min de marge, environ ${chance(c)} chances sur 100 de l'avoir.`);
    if (i === j.legs.length - 1 && j.endWalk) extra.push(`Ensuite : rejoindre ${opts.name(j.endWalk.to)} ${j.endWalk.mode} (environ ${j.endWalk.min} min).`);
    const e = rideEvent(leg.trip, leg.from, leg.to, midnight, { ...opts, extra });
    return i === 0 ? { ...e, alarmMin: ALARM_MIN, alarmText: `${e.summary} : départ dans ${ALARM_MIN} min, vérifiez les retards.` } : e;
  });
}

/** One event covering a whole journey (for the Google Calendar link). */
export function journeySummary(events, j, { name }) {
  const first = events[0];
  const last = events.at(-1);
  const from = j.startWalk ? j.startWalk.from : j.legs[0].trip.stops[j.legs[0].from].uic;
  const to = j.endWalk ? j.endWalk.to : j.legs.at(-1).trip.stops[j.legs.at(-1).to].uic;
  return {
    summary: `Train ${name(from)} → ${name(to)}`,
    start: first.start - 60 * (j.startWalk?.min ?? 0),
    end: last.end + 60 * (j.endWalk?.min ?? 0),
    location: first.location,
    description: events.map((e) => e.description.split("\n").filter((l) => l !== NOTE).join("\n")).concat(NOTE).join("\n\n"),
  };
}

/** Saves `text` as a calendar file (the phone offers to add it to its calendar). */
export function saveIcs(text, filename, doc = globalThis.document) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/calendar;charset=utf-8" }));
  const a = doc.createElement("a");
  a.href = url;
  a.download = filename;
  doc.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
