import { useContext } from "react";
import { WorkspacePreferences } from "./preferences";
export const today = (timezone = "Asia/Kolkata") =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
export const money = (
  value: string | number,
  currency = "INR",
  locale = "en-IN",
) => {
  const [integer, fraction = ""] = String(value).split(".");
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
    .formatToParts(BigInt(integer || "0"))
    .map((part) =>
      part.type === "fraction"
        ? fraction.padEnd(2, "0").slice(0, 2)
        : part.value,
    )
    .join("");
};
export const dateText = (date?: string | null, format = "DD/MM/YYYY") => {
  if (!date) return "—";
  const [year, month, day] = date.slice(0, 10).split("-");
  return format === "YYYY-MM-DD"
    ? [year, month, day].join("-")
    : format === "MM/DD/YYYY"
      ? [month, day, year].join("/")
      : [day, month, year].join("/");
};
export function scopeQuery(scope: string, timezone = "Asia/Kolkata") {
  const now = today(timezone),
    year = Number(now.slice(0, 4)),
    month = Number(now.slice(5, 7));
  if (scope === "all") return {};
  if (scope === "year")
    return { from: `${month < 4 ? year - 1 : year}-04-01`, to: now };
  if (scope === "last-month") {
    const end = new Date(`${now.slice(0, 7)}-01T12:00:00`);
    end.setDate(0);
    const last = `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}`;
    return { from: `${last}-01`, to: `${last}-${end.getDate()}` };
  }
  return { from: `${now.slice(0, 7)}-01`, to: now };
}

export function useFormats() {
  const preferences = useContext(WorkspacePreferences);
  return {
    today: () => today(preferences.timezone),
    money: (value: string | number, currency = "INR") =>
      money(value, currency, preferences.locale),
    dateText: (date?: string | null) => dateText(date, preferences.date_format),
    scopeQuery: (scope: string) => scopeQuery(scope, preferences.timezone),
  };
}
