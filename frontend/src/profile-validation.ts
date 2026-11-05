import type { IssuerInput, TaxProfileInput } from "./contracts";

export function billingProfileErrors(issuer: IssuerInput | null | undefined) {
  const errors: Record<string, string> = {};
  if (!issuer) return { display_name: "Create your billing profile before finalizing." };
  if (!issuer.display_name?.trim()) errors.display_name = "Enter your billing name.";
  for (const [key, label] of [["line1", "address line 1"], ["city", "city"], ["country", "country code"]] as const) {
    if (!issuer.billing_address?.[key]?.trim()) errors[`billing_address.${key}`] = `Enter your billing ${label}.`;
  }
  return errors;
}

const PAN_MESSAGE = "Use 5 uppercase letters, 4 digits, then 1 uppercase letter (for example, ABCDE1234F).";
const GSTIN_MESSAGE = "Use a 15-character GSTIN, such as 27ABCDE1234F1Z5.";
const GST_RATE_MESSAGE = "Enter a rate from 0 to 100, with up to 4 decimal places.";

export function validateTaxProfile(tax: TaxProfileInput) {
  const errors: Record<string, string> = {};
  if (tax.pan?.trim() && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(tax.pan.trim()))
    errors.pan = PAN_MESSAGE;
  if (tax.gst?.registered) {
    if (!tax.gst.gstin?.trim()) errors["gst.gstin"] = "Enter your GSTIN when GST registered.";
    else if (!/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(tax.gst.gstin.trim()))
      errors["gst.gstin"] = GSTIN_MESSAGE;
    if (tax.gst.default_tax_rate?.trim() && !/^(?:100(?:\.0{1,4})?|\d{1,2}(?:\.\d{1,4})?)$/.test(tax.gst.default_tax_rate.trim()))
      errors["gst.default_tax_rate"] = GST_RATE_MESSAGE;
  }
  return errors;
}
