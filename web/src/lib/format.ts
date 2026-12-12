// Same rounding as scout/brief.py's money() and pct(), so the numbers on screen match
// the figures quoted in the brief's text exactly.

export function money(value: number | null | undefined, currency: string): string {
  if (value == null) return "n/a";
  const rounded = value >= 10_000 ? Math.round(value / 1000) * 1000 : Math.round(value);
  return `${currency} ${rounded.toLocaleString("en-US")}`;
}

export function pct(share: number): string {
  return `${Math.round(share * 100)}%`;
}

export function compact(value: number): string {
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(
    value,
  );
}

export const MARKETS: Record<string, string> = {
  at: "Austria",
  au: "Australia",
  be: "Belgium",
  br: "Brazil",
  ca: "Canada",
  ch: "Switzerland",
  de: "Germany",
  es: "Spain",
  fr: "France",
  gb: "United Kingdom",
  in: "India",
  it: "Italy",
  mx: "Mexico",
  nl: "Netherlands",
  nz: "New Zealand",
  pl: "Poland",
  sg: "Singapore",
  us: "United States",
  za: "South Africa",
};

export function download(filename: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = Object.assign(document.createElement("a"), { href: url, download: filename });
  link.click();
  URL.revokeObjectURL(url);
}

export function slug(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
}
