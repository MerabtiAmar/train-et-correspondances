// DOM helpers shared by the pages: element builder, inline SVG icons (no emoji, docs/DESIGN.md),
// the 10-train delay dots and their key.

const SVG_NS = "http://www.w3.org/2000/svg";

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) if (c != null && c !== false && c !== "") node.append(c instanceof Node ? c : String(c));
  return node;
}

/** Replaces the content of #id; nodes, strings and nested arrays, empty values skipped. */
export const show = (id, ...nodes) => document.getElementById(id).replaceChildren(...nodes.flat(Infinity).filter((n) => n != null && n !== false && n !== ""));

// 24 x 24 stroke icons (1.75 px, round caps), drawn for this site.
export const ICONS = {
  locate: "M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M12 18.5a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13ZM12 14.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4Z",
  swap: "M8 4v15M4.5 7.5 8 4l3.5 3.5M16 20V5M12.5 16.5 16 20l3.5-3.5",
  calendar: "M4 6.5A1.5 1.5 0 0 1 5.5 5h13A1.5 1.5 0 0 1 20 6.5v12a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5ZM4 10h16M8.5 3v4M15.5 3v4",
  chevron: "m6 9 6 6 6-6",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM9.6 9.3a2.5 2.5 0 0 1 4.9.7c0 1.7-2.5 2.1-2.5 3.7M12 16.8v.2",
  alert: "M10.3 4.2 2.6 17.6A2 2 0 0 0 4.3 20.6h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0ZM12 9.5v4.2M12 16.8v.2",
  live: "M12 13.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3ZM8.2 15.8a5.4 5.4 0 0 1 0-7.6M15.8 8.2a5.4 5.4 0 0 1 0 7.6M5.4 18.6a9.3 9.3 0 0 1 0-13.2M18.6 5.4a9.3 9.3 0 0 1 0 13.2",
  external: "M14 4h6v6M20 4l-9 9M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10",
  arrow: "M4.5 12h15M13.5 6l6 6-6 6",
  train: "M7 3.5h10a2.5 2.5 0 0 1 2.5 2.5v8.5a2.5 2.5 0 0 1-2.5 2.5H7a2.5 2.5 0 0 1-2.5-2.5V6A2.5 2.5 0 0 1 7 3.5ZM4.5 10.5h15M8.5 14v.2M15.5 14v.2M8 17l-2.5 3.5M16 17l2.5 3.5",
  close: "M6 6l12 12M18 6 6 18",
};

/** Inline SVG icon, decorative (the text next to it carries the meaning). */
export function icon(name, cls = "icon") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

export const DOT_CLASSES = [["ok", "à l'heure"], ["late", "petit retard"], ["bad", "gros retard"], ["x", "supprimé"]];

/** Ten trains, one mark each: disc on time, ring small delay, square big delay, cross cancelled.
 *  `counts` {ok, late, bad, x} sums to 10; `label` is read by screen readers instead. */
export function dots(counts, label, big = false) {
  const marks = DOT_CLASSES.flatMap(([k]) => Array.from({ length: counts[k] ?? 0 }, () => el("span", { class: `d d-${k}` })));
  const a11y = label ? { role: "img", "aria-label": label } : { "aria-hidden": "true" }; // null: the text next to it says it
  return el("span", { class: `dots${big ? " big" : ""}`, ...a11y }, marks);
}

/** The key of the dots: shape and word of each class (`extra`: more [class, word] pairs). */
export function dotKey(extra = []) {
  return el("div", { class: "dkey", "aria-hidden": "true" }, [...DOT_CLASSES, ...extra].map(([k, word]) => el("span", {}, el("span", { class: `d d-${k}` }), word)));
}
