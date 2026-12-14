# Design direction (site/)

One stylesheet (`site/app/style.css`) and these rules for every page. Read before changing a page.
Sources of the choices: docs/decisions/0019-design-system.md.

## Who and what
Travellers on a phone, often in a hurry, many not at ease with numbers. One question per screen:
"will I make it?" (search), "is this train usually on time?" (train page), "can I trust these
figures?" (reliability page). The answer comes first, in words and one figure; details are one tap
away, never only in a hover tooltip.

## Words (French, plain)
- Classes of delay, always these words: **à l'heure** (moins de 5 min), **petit retard**
  (5 à 14 min), **gros retard** (15 min ou plus), **supprimé**.
- Shares as natural frequencies on a common denominator of 10: « à l'heure 7 fois sur 10 ».
  A rare event below 1 in 10 says « rarement (1 fois sur 50) ». Never "pt", "AUC", "relatif",
  "calibration" outside the technical section of the reliability page.
- Risk of missing a connection: verbal label + frequency, « Fiable · ratée 1 fois sur 16 ».
  Labels: Fiable (risk < 10 %), Assez fiable (10 to 25 %), Risqué (> 25 %).
- Sentences short, one idea each, active voice, "vous". Numbers in digits. No jargon, no emoji.

## Look
- Paper and ink: warm off-white page, white cards with a 1px rule, no shadows (except menus),
  10px radius. Dark mode is designed, not inverted.
- Type: Atkinson Hyperlegible Next (text, 200-800) and Atkinson Hyperlegible Mono (times, train
  numbers, durations: the departure-board voice). Both OFL, self-hosted in `site/fonts/`.
  Body 17px / 1.5; small text never under 14px; line length <= 70 characters.
- Colour roles (tokens in style.css): ink, ink-2 (secondary text, >= 7:1), line, paper, card,
  accent cobalt (links, primary button, rail line), and the delay status scale ok / late / bad /
  cancelled, validated for colour blindness (dataviz validator, light and dark). Status colours
  always come with a shape and a word: ok = disc, petit retard = ring, gros retard = square,
  supprimé = cross.
- Icons: inline SVG, 1.75px stroke, 20px, `currentColor`; no emoji.
- The signature: the rail line (timeline of stops and connections) and the 10-train icon array.

## Layout and navigation
- Header on every page: mark + name, then three visible links: Trajets, Un train, Fiabilité.
  The footer repeats them with Mentions légales and the data licences.
- Content column 720px (900px for result lists on desktop); touch targets >= 44px.
- Explanations: a visible "?" button that opens the text in place (details element), or the help
  dialog; hover tooltips only repeat what is already on screen.
- Station fields: a city first (« Paris · toutes les gares »), then its stations; the result
  cards then say which station each journey uses (ADR 0020).
- Fields that ask for a number from a document: a short visible hint (format + example), and
  « Où le trouver ? » opening an illustrated guide in place (ADR 0020).
