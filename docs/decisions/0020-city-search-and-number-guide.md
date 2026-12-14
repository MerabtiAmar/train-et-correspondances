# 0020 — Search by city; guide to find a train number

Status: accepted (2026-12-14)

## City search
- Travellers know their city, not always the right station (Paris -> Dijon leaves from Gare de
  Lyon, not Gare de l'Est). The station list now starts with « Paris · toutes les gares ».
- A city groups the stations whose name starts with it, within 15 km of the busiest one
  (`cityOf`, `cities` in `site/app/plan.mjs`): Paris = its 8 terminals, Avignon = Centre + TGV,
  Clermont-Ferrand also takes "Clermont la Pardieu". Not Lyon Saint-Exupéry (21 km), not Valence
  d'Agen (another town). 71 cities on the 2026-12-14 timetable, built in the browser.
- Why names and not communes: no new data source, and the TGV stations named after their city
  (Valence TGV, Besançon Franche-Comté TGV) belong to it for a traveller, while they sit in
  other communes.
- The planner takes several origins and destinations (any of them will do); when the same train
  serves several stations of the city, the busiest one is used (board at Marseille Saint-Charles
  rather than Blancarde, get off at Nice-Ville rather than Saint-Augustin). Each journey card
  then names its stations.

## Train number guide (« Où le trouver ? »)
- Short hint always visible under the label (4 à 6 chiffres, par exemple 6611), as GOV.UK and
  the Canadian design system advise for help most users need.
- The longer help opens in place (disclosure button, `aria-expanded`), not in a tooltip or a
  modal: a simplified ticket with the number framed (as impots.gouv frames the numéro fiscal),
  where to look (ticket, app, e-mail, station screens), what not to type, and what to do without
  a number (TER tickets are often valid on several trains: search the journey instead). It opens
  by itself when the number is missing or unknown.
- The example follows the layout of a real SNCF Connect TGV INOUI e-ticket (number under the
  departure station, after « TGV INOUI »; facts in `.claude/rules/tickets.md`), with a real train
  (6703 Paris Gare de Lyon 09h20 -> Dijon 10h56) and the two numbers people mistake for it
  (« Dossier voyage », 6 letters; « N° e-billet », 9 digits, refused by the field). Other sellers
  differ: the example says so.
