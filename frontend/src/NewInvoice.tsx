import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { Editor, type EditorSeed } from "./Editor";
import type { ComponentProps } from "react";
import { today } from "./format";
import { blankService } from "./invoice-model";
import { ErrorNotice } from "./ui";

async function optional<T>(request: Promise<T>): Promise<T | null> {
  try { return await request; }
  catch (error) {
    if (error instanceof ApiError && error.code.includes("NOT_FOUND")) return null;
    throw error;
  }
}

export function NewInvoice(props: Omit<ComponentProps<typeof Editor>, "initial" | "seed">) {
  const [seed, setSeed] = useState<EditorSeed>();
  const [error, setError] = useState<unknown>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    const clientId = new URLSearchParams(location.hash.split("?")[1]).get("client");
    Promise.all([
      optional(api.issuer()), optional(api.tax()), api.settings(),
      clientId ? api.client(clientId) : null,
    ]).then(([issuer, tax, settings, client]) => {
      if (active) setSeed({ issuer, client, input: {
        client_id: client?.id ?? null,
        issue_date: today(settings.timezone), due_date: null, notes: null,
        template_id: settings.default_invoice_template_id ?? "standard-v1",
        tax: {
          enabled: tax?.gst?.registered ?? false,
          rate: tax?.gst?.default_tax_rate ?? null,
          reverse_charge: tax?.gst?.reverse_charge_applicable_by_default ?? false,
          place_of_supply: null,
        },
        overrides: {}, line_items: [blankService()],
      } });
    }).catch((error) => { if (active) setError(error); });
    return () => { active = false; };
  }, [attempt]);
  return seed ? <Editor {...props} initial={null} seed={seed} /> : <>
    {!error && <p className="loading" role="status">Loading invoice details…</p>}
    <ErrorNotice error={error} retry={() => { setError(null); setAttempt((value) => value + 1); }} />
  </>;
}
