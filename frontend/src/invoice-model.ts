import type { Draft, DraftInput, LineInput, InvoiceTax } from "./contracts";
export const draftInput = (d: Draft): DraftInput => ({
  client_id: d.client_id,
  issue_date: d.issue_date,
  due_date: d.due_date,
  currency: d.currency,
  notes: d.notes,
  tax: d.tax,
  template_id: d.template_id,
  overrides: d.overrides,
  line_items: d.line_items.map(
    ({ description, billing_mode, quantity_value, unit_rate, sac_code }) => ({
      description,
      billing_mode,
      quantity_value,
      unit_rate,
      sac_code,
    }),
  ),
});
function scaled(value: string | undefined | null, places: number) {
  if (!value || !/^\d+(\.\d+)?$/.test(value)) return 0n;
  const [a, b = ""] = value.split(".");
  return (
    BigInt(a) * 10n ** BigInt(places) +
    BigInt(b.padEnd(places, "0").slice(0, places))
  );
}
const round = (n: bigint, d: bigint) => (n + d / 2n) / d;
const decimal = (c: bigint) =>
  `${c / 100n}.${String(c % 100n).padStart(2, "0")}`;
export function calculate(
  lines: LineInput[],
  tax: InvoiceTax,
  issuerState?: string,
) {
  const cents = lines.map((l) =>
    round(scaled(l.quantity_value, 6) * scaled(l.unit_rate, 4), 100000000n),
  );
  const subtotal = cents.reduce((a, b) => a + b, 0n);
  const taxTotal = tax.enabled
    ? round(subtotal * scaled(tax.rate, 4), 1000000n)
    : 0n;
  const sameState = issuerState && issuerState === tax.place_of_supply;
  const cgst = sameState ? round(taxTotal, 2n) : 0n;
  return {
    components: {
      cgst: decimal(cgst),
      sgst: decimal(sameState ? taxTotal - cgst : 0n),
      igst: decimal(sameState ? 0n : taxTotal),
    },
    lines: cents.map(decimal),
    subtotal: decimal(subtotal),
    tax: decimal(taxTotal),
    total: decimal(subtotal + (tax.reverse_charge ? 0n : taxTotal)),
  };
}
