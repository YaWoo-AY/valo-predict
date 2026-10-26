export const pct = (p: number, digits = 0) => `${(p * 100).toFixed(digits)}%`;

export function shortDate(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function dateTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString("en-AU", {
    weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
  }) + " UTC";
}

export const REGION_LABEL: Record<string, string> = {
  americas: "Americas", emea: "EMEA", pacific: "Pacific", china: "China",
};

export function teamLabel(t: { name: string; tag: string | null }): string {
  return t.tag && t.tag.length <= 5 ? t.tag : t.name;
}
