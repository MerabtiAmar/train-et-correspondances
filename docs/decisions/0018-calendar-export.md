# 0018 — Calendar export: a file built in the browser, no subscription feed

Status: accepted (2026-12-14)

## Decision
- Journey details (search page): "Ajouter à mon agenda (.ics)" saves an iCalendar file with one
  event per train (times in UTC, the connection after it, link to the train page with the
  traveller's stations and day, alarm 30 min before the first train), and "Google Agenda" opens
  one event for the whole journey.
- Train page: the same for one ride, boarding and alighting stations chosen in two lists (preset
  by the journey that linked to the page: `train?n=&de=&a=&j=`).
- Built by `site/app/ics.mjs` in the browser (RFC 5545: CRLF, escaped text, lines folded at 75
  octets); stable UIDs (train, day, stations) so importing again updates the event.

## Why not the plan's subscription per train (P3)
A webcal feed per train needs Worker code or ~17 000 static files (static assets only today, free
plan file limit), and calendar apps refresh subscriptions every 8-24 h: it could never carry live
delays, which is what an alert is for. The file covers "add my trip"; the train page linked from
the event carries the live state. Revisit with e-mail or push alerts (P6).

## Google Calendar link
Google Calendar's Android app cannot open .ics files. The link sends the trip to Google only when
the traveller taps it (stated on mentions.html).
