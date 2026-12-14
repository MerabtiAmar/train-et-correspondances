# 0019 — Design system: plain words, ten dots, one stylesheet

Status: accepted (2026-12-14)

## Context
Owner review (12-14): the site worked but read like a dashboard. "à l'heure 67 % · 15 min+ 24 %"
was not understood, key facts sat in hover tooltips (invisible on phones), each page had its own
inline CSS and a "← Retour" link instead of navigation, and the look was generic (system font,
emoji, green pills).

## Decision (rules in docs/DESIGN.md)
- **Words**: four delay classes everywhere: à l'heure (< 5 min), petit retard (5-14), gros retard
  (15 or more), supprimé. Shares as natural frequencies on 10 ("7 fois sur 10"), rare events as
  "rarement (1 fois sur 40)" (`punctuality.freq`, `oneIn`). Connection risk: Fiable / Assez fiable /
  Risqué + "ratée 1 fois sur 15" (`plan.riskWords`).
- **Ten dots** (icon array) for a train's punctuality: disc, ring, square, cross, so the status
  colour is never alone; a key next to them; the same shapes for the 28-day calendar of the train
  page and for the verdict badges.
- **Navigation**: the same header on every page (Trajets, Un train, Fiabilité, visible, no
  hamburger) and footer (legal page, licences). Help is a button and a bottom sheet, not tooltips.
- **Look**: paper and ink, cobalt accent, Atkinson Hyperlegible Next and Mono (OFL, self-hosted,
  51 KB), inline SVG icons, no emoji; one stylesheet `site/app/style.css`; designed dark mode.
- **Reliability page**: the answer first ("6 correspondances ratées sur 100, le site en
  annonçait 8") with a verdict; method, model cards and charts folded under "Détails techniques".
- Colours checked with the dataviz validator: status ok/late/bad pass CVD in light and dark (dark
  in the 6-8 floor band, legal with the shapes); chart series blue / orange / violet pass all
  checks in both modes.

## Sources
Kay et al., CHI 2016 (quantile dotplots for bus arrival); Fernandes et al., CHI 2018 (dotplots
beat text for decisions); Galesic et al. 2009 (icon arrays for low numeracy); Gigerenzer,
natural frequencies; Budescu et al. (IPCC: words + numbers); NN/g on tooltips and hamburger
menus; WCAG 2.2 1.4.1, 1.4.11, 2.5.8; Baymard on autocomplete (4-8 suggestions).

## Consequences
`shares()` now returns {ok, late, bad, x}; `pctText` is gone; `reliabilityLabel` tones are the
CSS status classes. Tests check every page links the stylesheet, has the shared header and footer,
and that every class used by a page or script has a rule.
