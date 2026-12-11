// Audience measure: Cloudflare Web Analytics (free, no cookie, no browser storage, aggregated
// counts only; described on mentions.html). The token comes from the Cloudflare dashboard
// (Web Analytics > Add a site > the site's hostname > JS snippet). It is public by design: the
// snippet puts it in every page. Empty token = no measure, nothing is loaded.

export const ANALYTICS_TOKEN = "2b2333ff45894dc88d981c890fd77c45";
export const BEACON = "https://static.cloudflareinsights.com/beacon.min.js";

/** Add the Cloudflare beacon to the page once; returns the script element (null if off). */
export function startAnalytics(doc = globalThis.document, token = ANALYTICS_TOKEN) {
  if (!token || !doc || doc.querySelector("script[data-cf-beacon]")) return null;
  const script = doc.createElement("script");
  script.type = "module"; // as in the dashboard's snippet
  script.src = BEACON;
  script.setAttribute("data-cf-beacon", JSON.stringify({ token }));
  doc.head.append(script);
  return script;
}
