import { Alert, Button, Checkbox, Select, Textarea } from "@mantine/core";
import { useEffect, useEffectEvent, useRef, useState, type RefObject } from "react";
import type {
  Client,
  Draft,
  DraftInput,
  Invoice,
  InvoiceTax,
  LineInput,
  IssuerInput,
  ClientInput,
  TaxProfile,
  FieldError,
} from "./contracts";
import { api, ApiError, assetUrl } from "./api";
import { ClientFields, ClientForm, PartyFields, PaymentFields } from "./Profiles";
import { ClientSelect } from "./ClientSelect";
import { blankService, calculate, draftInput, meaningfulNewInvoice } from "./invoice-model";
import { Confirm, ErrorNotice, Field, Modal } from "./ui";
import { useFormats } from "./format";
import { billingProfileErrors } from "./profile-validation";
import {
  clearFinalization, rememberFinalization,
  type DraftRecovery, type FinalizationCommand,
} from "./invoice-recovery";

export type EditorSeed = { input: DraftInput; issuer: IssuerInput | null; client: Client | null };

function mergeEdits(base: DraftInput, local: DraftInput, remote: DraftInput) {
  const merged = { ...remote };
  let conflict = false;
  for (const key of Object.keys(local) as Array<keyof DraftInput>) {
    if (JSON.stringify(local[key]) === JSON.stringify(base[key])) continue;
    if (JSON.stringify(remote[key]) !== JSON.stringify(base[key])
      && JSON.stringify(remote[key]) !== JSON.stringify(local[key])) conflict = true;
    Object.assign(merged, { [key]: local[key] });
  }
  return { merged, conflict };
}

const clientOverridePaths = [
  "entity_type", "display_name", "legal_name", "contact.name", "contact.email",
  "contact.phone", "billing_address.line1", "billing_address.line2",
  "billing_address.city", "billing_address.state", "billing_address.postal_code",
  "billing_address.country", "tax_info.pan", "tax_info.gstin",
] as const;

function invoiceParty<T extends ClientInput | IssuerInput>(client: T, overrides: DraftInput["overrides"], party: "client" | "issuer"): T {
  const result = structuredClone(client);
  for (const [key, value] of Object.entries(overrides ?? {})) {
    if (!key.startsWith(`${party}.`)) continue;
    const path = key.slice(party.length + 1);
    const parts = path.split(".");
    let target = result as unknown as Record<string, unknown>;
    for (const part of parts.slice(0, -1)) {
      target = (target[part] ??= {}) as Record<string, unknown>;
    }
    target[parts.at(-1)!] = value;
  }
  return result;
}

function issuerChanges(before: IssuerInput, after: IssuerInput): Record<string, string | null> {
  const changes: Record<string, string | null> = {};
  function compare(previous: Record<string, unknown>, next: Record<string, unknown>, prefix: string) {
    for (const [key, value] of Object.entries(next)) {
      const path = `${prefix}.${key}`;
      if (value && typeof value === "object") compare((previous[key] ?? {}) as Record<string, unknown>, value as Record<string, unknown>, path);
      else if (value !== previous[key]) changes[path] = value as string | null;
    }
  }
  compare(before as Record<string, unknown>, after as Record<string, unknown>, "issuer");
  return changes;
}

export function Editor({
  initial,
  seed,
  persisted,
  done,
  leave,
  onDirty,
  profile,
  account,
  recovery,
  captureRecovery,
  clearRecovery,
}: {
  account: string;
  recovery?: DraftRecovery["edits"];
  captureRecovery: RefObject<(() => DraftRecovery | null) | null>;
  clearRecovery: () => void;
  onDirty: (v: boolean) => void;
  profile: (draftId: string) => void;
  initial: Draft | null;
  seed?: EditorSeed;
  persisted?: (id: string) => void;
  done: (i: Invoice) => void;
  leave: () => void;
}) {
  const { money, today } = useFormats();
  const [opening] = useState(() => {
    const input = initial ? draftInput(initial) : seed!.input;
    const base = { ...input, line_items: input.line_items?.length ? input.line_items : [blankService()] };
    if (!recovery) return { base, body: base, conflict: null };
    const combined = mergeEdits(recovery.base, recovery.input, base);
    return combined.conflict && initial
      ? { base: recovery.base, body: recovery.input, conflict: initial }
      : { base, body: combined.merged, conflict: null };
  });
  const [body, setBody] = useState<DraftInput>(opening.body),
    [draft, setDraft] = useState(initial),
    [clients, setClients] = useState<Client[]>(seed?.client ? [seed.client] : []),
    [issuerState, setIssuerState] = useState<string>(),
    [taxProfile, setTaxProfile] = useState<TaxProfile | null>(null),
    [error, setError] = useState<unknown>(),
    [status, setStatus] = useState(initial && JSON.stringify(opening.base) === JSON.stringify(opening.body)
      ? "Saved" : "Not saved"),
    [review, setReview] = useState(false),
    [reviewErrors, setReviewErrors] = useState<Array<Pick<FieldError, "path" | "message">>>([]),
    [reviewLoading, setReviewLoading] = useState(false),
    [setupLoading, setSetupLoading] = useState(false),
    [createClient, setCreateClient] = useState(false),
    [syncClient, setSyncClient] = useState(false),
    [editIssuer, setEditIssuer] = useState(false),
    [discard, setDiscard] = useState(false),
    [conflict, setConflict] = useState<Draft | null>(opening.conflict),
    [pending, setPending] = useState(false);
  const current = useRef(body),
    saved = useRef(opening.base),
    defaults = useRef(opening.base),
    server = useRef(initial),
    saving = useRef<Promise<Draft> | null>(null),
    mounted = useRef(true),
    finalCommand = useRef<FinalizationCommand | null>(null),
    openingRoute = useRef(location.hash.slice(1)),
    copyBody = JSON.stringify(body);
  current.current = body;
  const dirty = server.current
    ? JSON.stringify(body) !== JSON.stringify(saved.current)
    : meaningfulNewInvoice(body, defaults.current);
  const preparing = reviewLoading || setupLoading;
  const capture = useEffectEvent((): DraftRecovery | null => {
    if (!dirty && !finalCommand.current) return null;
    return {
      route: server.current ? `/draft/${server.current.id}` : openingRoute.current,
      edits: dirty ? { base: saved.current, input: current.current } : undefined,
    };
  });
  useEffect(() => {
    captureRecovery.current = () => capture();
    return () => { captureRecovery.current = null; };
  }, [captureRecovery]);
  useEffect(() => {
    if (recovery && !dirty && !conflict) clearRecovery();
  }, [recovery, dirty, conflict, clearRecovery]);
  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    const id = opening.body.client_id;
    if (!id || id === seed?.client?.id) return;
    let active = true;
    api
      .client(id)
      .then((client) => {
        if (active)
          setClients((list) =>
            list.some((saved) => saved.id === client.id)
              ? list
              : [...list, client],
          );
      })
      .catch((error) => {
        if (active) setError(error);
      });
    return () => {
      active = false;
    };
  }, [opening.body.client_id, seed?.client?.id]);
  useEffect(() => {
    let active = true;
    api
      .tax()
      .then((t) => {
        if (active) { setIssuerState(t.gst?.gstin?.slice(0, 2)); setTaxProfile(t); }
      })
      .catch((e) => {
        if (active && !(e instanceof ApiError && e.code.includes("NOT_FOUND")))
          setError(e);
      });
    return () => {
      active = false;
    };
  }, []);
  function edit(patch: Partial<DraftInput>) {
    setBody((b) => ({ ...b, ...patch }));
    setStatus("Not saved");
    setError(null);
  }
  async function save(): Promise<Draft | null> {
    if (saving.current) {
      await saving.current;
      return save();
    }
    if (!server.current && !meaningfulNewInvoice(current.current, defaults.current)) return null;
    if (server.current && JSON.stringify(current.current) === JSON.stringify(saved.current))
      return server.current;
    const value = structuredClone(current.current),
      base = saved.current;
    const patch = Object.fromEntries(
      Object.entries(value).filter(
        ([key, value]) =>
          JSON.stringify(value) !==
          JSON.stringify(base[key as keyof DraftInput]),
      ),
    ) as DraftInput;
    setStatus("Saving…");
    const existing = server.current;
    const operation = (existing
      ? api.saveDraft(existing.id, existing.revision, patch)
      : api.createDraft({ ...value, tax: JSON.stringify(value.tax) === JSON.stringify(defaults.current.tax) ? undefined : value.tax }))
      .then((result) => {
        if (mounted.current && recovery) clearRecovery();
        server.current = result;
        if (!existing && mounted.current) persisted?.(result.id);
        const remote = draftInput(result);
        const next = { ...remote };
        for (const key of Object.keys(current.current) as Array<
          keyof DraftInput
        >) {
          if (
            JSON.stringify(current.current[key]) !== JSON.stringify(value[key])
          )
            Object.assign(next, { [key]: current.current[key] });
        }
        saved.current = remote;
        current.current = next;
        if (mounted.current) {
          setBody(next);
          setDraft(result);
          setStatus(
            JSON.stringify(current.current) === JSON.stringify(remote)
              ? "Saved"
              : "Not saved",
          );
        }
        return result;
      })
      .catch(async (e) => {
        if (e instanceof ApiError && e.code === "STALE_DRAFT_REVISION" && server.current) {
          const latest = await api.draft(server.current.id, true),
            remote = draftInput(latest);
          const local = current.current;
          const { merged, conflict } = mergeEdits(base, local, remote);
          if (!conflict) {
            server.current = latest;
            saved.current = remote;
            current.current = merged;
            setBody(merged);
            setStatus("Not saved");
            return latest;
          }
          setConflict(latest);
        }
        if (e instanceof ApiError && e.code === "DRAFT_FINALIZED") {
          current.current = saved.current;
          setBody(saved.current);
          setPending(true);
          setError(
            new Error(
              "This draft was finalized elsewhere. Return to Invoices to view the issued record.",
            ),
          );
          setStatus("Finalized elsewhere");
        } else {
          setError(e);
          setStatus("Not saved");
        }
        throw e;
      })
      .finally(() => {
        saving.current = null;
      });
    saving.current = operation;
    return operation;
  }
  const saveLatest = useEffectEvent(save);
  const canReconnect = useEffectEvent(() => dirty && !conflict && !pending && !discard && !review);
  useEffect(() => {
    if (!dirty || conflict || pending || discard || review) return;
    const timer = window.setTimeout(() => {
      if (navigator.onLine) void saveLatest().catch(() => {});
    }, server.current ? 800 : 5000);
    return () => clearTimeout(timer);
  }, [copyBody, dirty, conflict, pending, discard, review]);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const reconnect = () => {
      let attempts = 0;
      const retry = () => {
        if (!canReconnect()) return;
        void saveLatest().catch((e) => {
          if (
            e instanceof ApiError &&
            e.code === "CONNECTION_ERROR" &&
            mounted.current &&
            navigator.onLine &&
            attempts++ < 2
          )
            timer = setTimeout(retry, 1000 * 2 ** attempts);
        });
      };
      retry();
    };
    window.addEventListener("online", reconnect);
    return () => {
      window.removeEventListener("online", reconnect);
      clearTimeout(timer);
    };
  }, []);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const issuerSource = draft?.resolved_issuer ?? seed?.issuer;
  const issuer = issuerSource ? invoiceParty(issuerSource, body.overrides, "issuer") : null;
  const masterClient = body.client_id
    ? (draft?.client_id === body.client_id ? draft.resolved_client : null)
      ?? clients.find((client) => client.id === body.client_id)
    : null;
  const client = masterClient ? invoiceParty(masterClient, body.overrides, "client") : null;
  const lines = body.line_items ?? [],
    tax = body.tax ?? { enabled: false },
    totals = calculate(lines, tax, issuerState);
  function line(index: number, patch: Partial<LineInput>) {
    edit({
      line_items: lines.map((l, i) => (i === index ? { ...l, ...patch } : l)),
    });
  }
  function taxEdit(patch: Partial<InvoiceTax>) {
    edit({ tax: { ...tax, ...patch } });
  }
  function selectClient(client: Client | null) {
    if (client) setClients((list) => [...list.filter((saved) => saved.id !== client.id), client]);
    edit({ client_id: client?.id ?? null, overrides: Object.fromEntries(
      Object.entries(body.overrides ?? {}).filter(([path]) => !path.startsWith("client.")),
    ) });
  }
  const fieldError = (path: string) =>
    error instanceof ApiError
      ? error.fields.find((e) => e.path.replace(/^overrides\./, "") === path)?.message
      : undefined;
  const partyErrors = (party: "client" | "issuer") => error instanceof ApiError
    ? Object.fromEntries(error.fields.filter((field) => field.path.replace(/^overrides\./, "").startsWith(`${party}.`))
      .map((field) => [field.path.replace(/^overrides\./, "").slice(party.length + 1), field.message]))
    : undefined;
  async function saveAll() {
    let latest = await save();
    while (JSON.stringify(current.current) !== JSON.stringify(saved.current)) latest = await save();
    return latest;
  }
  async function prepareReview() {
    setReviewLoading(true);
    setError(null);
    try {
      let latest = await saveAll();
      if (!latest) return;
      latest = await api.draft(latest.id, true);
      try {
        const tax = await api.tax(true);
        setTaxProfile(tax);
        setIssuerState(tax.gst?.gstin?.slice(0, 2));
      } catch (error) {
        if (!(error instanceof ApiError && error.code.endsWith("NOT_FOUND"))) throw error;
        setIssuerState(undefined);
        setTaxProfile(null);
      }
      setReviewErrors(latest.finalization_errors);
      const input = draftInput(latest);
      server.current = latest;
      saved.current = input;
      current.current = input;
      setBody(input);
      setDraft(latest);
      setStatus("Saved");
      setReview(true);
    } catch (error) { setError(error); }
    finally { setReviewLoading(false); }
  }
  async function continueSetup() {
    setSetupLoading(true);
    try {
      const latest = await saveAll() ?? await api.createDraft(current.current);
      profile(latest.id);
    } catch (error) { setError(error); }
    finally { setSetupLoading(false); }
  }
  const billingIssues = reviewErrors.filter((field) => /^(issuer|tax_profile)/.test(field.path));
  function fixInvoiceDetails() {
    setError(new ApiError("Complete the required invoice details.", "FINALIZATION_BLOCKED", reviewErrors));
    setReview(false);
    requestAnimationFrame(() => {
      const field = document.querySelector<HTMLElement>('[aria-invalid="true"]');
      const details = field?.closest("details");
      if (details) details.open = true;
      field?.focus();
      field?.scrollIntoView({ block: "center" });
    });
  }
  function errorLabel(path: string) {
    const parts = path.split(".");
    const group = parts[0] === "line_items" && parts.length > 1 ? `Service ${Number(parts[1]) + 1}`
      : /^(issuer|tax_profile)/.test(path) ? "Billing profile" : path.startsWith("client") ? "Client" : "Invoice";
    const labels: Record<string, string> = { line1: "address line 1", city: "city", country: "country", display_name: "name", issue_date: "issue date", due_date: "due date", quantity_value: "quantity / hours", unit_rate: "rate", description: "description", sac_code: "SAC", rate: "GST rate", place_of_supply: "place of supply", gstin: "GSTIN", reverse_charge: "reverse charge" };
    return `${group}${labels[parts.at(-1)!] ? ` · ${labels[parts.at(-1)!]}` : ""}`;
  }
  return (
    <>
      <header className="page-header">
        <div>
          <Button variant="subtle"
            className="text-button"
            onClick={() => {
              if (!dirty || window.confirm("Leave with unsaved changes?"))
                leave();
            }}
          >
            ← Invoices
          </Button>
          <h1>New invoice</h1>
        </div>
        <div className="actions">
          <span
            className={`save-status ${dirty ? "unsaved" : ""}`}
            role="status"
          >
            {status}
          </span>
          <Button
            onClick={() => void save().catch(() => {})}
            disabled={!dirty || pending || preparing}
          >
            Save draft
          </Button>
          <Button variant="filled"
            className="primary"
            loading={reviewLoading}
            disabled={!!conflict || pending || setupLoading || status === "Saving…" || (!server.current && !dirty)}
            onClick={() => void prepareReview()}
          >
            Review invoice <span aria-hidden="true">→</span>
          </Button>
        </div>
      </header>
      <ErrorNotice error={error} />
      {pending && <Button onClick={leave}>Return to invoices</Button>}
      <div className="editor-layout">
        <fieldset className="editor-form" disabled={pending || preparing}>
          <section className="form-section">
            <details className="billing-details">
              <summary>
                <span>Billing profile</span>
                <span className={`disclosure-meta ${!issuer ? "missing-profile" : ""}`}>
                  {issuer ? `${issuer.display_name || "Unnamed profile"}${Object.keys(billingProfileErrors(issuer)).length ? " · Incomplete" : ""}` : "Missing billing profile"}
                </span>
              </summary>
              {issuer ? <>
                <dl className="billing-overview">
                  <div><dt>Billing name</dt><dd>{issuer.display_name || "Not set"}</dd></div>
                  {issuer.legal_name && <div><dt>Legal name</dt><dd>{issuer.legal_name}</dd></div>}
                  <div><dt>Business type</dt><dd>{issuer.entity_type === "organization" ? "Organization" : "Individual"}</dd></div>
                  <div><dt>Billing address</dt><dd>{[
                    issuer.billing_address?.line1, issuer.billing_address?.line2,
                    [issuer.billing_address?.city, issuer.billing_address?.state, issuer.billing_address?.postal_code].filter(Boolean).join(", "),
                    issuer.billing_address?.country,
                  ].filter(Boolean).map((line, index) => <span className="party-line" key={index}>{line}</span>)}</dd></div>
                  {issuer.contact?.email && <div><dt>Email</dt><dd>{issuer.contact.email}</dd></div>}
                  {issuer.contact?.phone && <div><dt>Phone</dt><dd>{issuer.contact.phone}</dd></div>}
                  <div><dt>Tax registration</dt><dd>{taxProfile?.gst?.registered ? "GST registered" : "Unregistered"}</dd></div>
                  {taxProfile?.pan && <div><dt>PAN</dt><dd>{taxProfile.pan}</dd></div>}
                  {taxProfile?.gst?.gstin && <div><dt>GSTIN</dt><dd>{taxProfile.gst.gstin}</dd></div>}
                  {taxProfile?.gst?.default_tax_rate && <div><dt>Default GST rate</dt><dd>{taxProfile.gst.default_tax_rate}%</dd></div>}
                  {taxProfile?.gst?.registered && <div><dt>Reverse charge by default</dt><dd>{taxProfile.gst.reverse_charge_applicable_by_default ? "Yes" : "No"}</dd></div>}
                  {Object.entries(issuer.payment_details ?? {}).filter(([, value]) => value).map(([key, value]) =>
                    <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{value}</dd></div>)}
                  <div><dt>Invoice template</dt><dd>Standard</dd></div>
                  {(["logo", "signature"] as const).map((purpose) => {
                    const id = issuer.branding?.[`${purpose}_asset_id`];
                    return id ? <div key={purpose}><dt>{purpose === "logo" ? "Logo" : "Signature"}</dt><dd><img className="asset-preview" src={assetUrl(id)} alt={`Issuer ${purpose}`} /></dd></div> : null;
                  })}
                </dl>
              </> : <p className="muted">Set up your billing details before finalizing this invoice.</p>}
              <div className="actions">
                <Button disabled={!!conflict || pending || reviewLoading} loading={setupLoading} onClick={() => void continueSetup()}>
                  {issuer ? "Edit billing profile" : "Set up billing profile"}
                </Button>
                {issuer && <Button variant="subtle" disabled={pending || preparing}
                  onClick={() => setEditIssuer(true)}>Edit seller for this invoice</Button>}
              </div>
            </details>
          </section>
          <section className="form-section">
            <h2>Invoice details</h2>
            <div className="form-grid">
              <div className="invoice-client-select"><ClientSelect
                selectedId={body.client_id ?? null}
                selectedName={
                  client?.display_name ??
                  "Loading client…"
                }
                error={fieldError("client_id")}
                onChange={selectClient}
              /></div>
              <Field
                label="Issue date"
                type="date"
                value={body.issue_date ?? ""}
                onChange={(e) => edit({ issue_date: e.target.value || null })}
                error={fieldError("issue_date")}
              />
              <Field
                label="Due date"
                type="date"
                error={fieldError("due_date")}
                value={body.due_date ?? ""}
                onChange={(e) => edit({ due_date: e.target.value || null })}
              />
            </div>
          </section>
          <section className="form-section">
            <div className="client-information-section">
            <details className="client-details" open key={body.client_id ?? "no-client"}>
              <summary>Client information</summary>
              <p className="muted">{body.client_id ? "These changes apply to this invoice. The saved client stays unchanged." : "Select a client above or create a new one."}</p>
              {body.client_id && <>
              {client && <ClientFields
                value={client}
                fieldErrors={partyErrors("client")}
                change={(next) => {
                  const overrides = { ...body.overrides };
                  const read = (value: ClientInput, path: string) => {
                    let result: unknown = value;
                    for (const part of path.split(".")) result = (result as Record<string, unknown> | null)?.[part];
                    return (result ?? null) as string | null;
                  };
                  for (const path of clientOverridePaths) {
                    const value = read(next, path);
                    if (value !== read(client, path)) overrides[`client.${path}`] = value;
                  }
                  edit({ overrides });
                }}
              />}
              <Button
                disabled={
                  !body.client_id ||
                  !Object.keys(body.overrides ?? {}).some((k) =>
                    k.startsWith("client."),
                  )
                }
                onClick={() => setSyncClient(true)}
              >
                Save these changes to client
              </Button>
              </>}
            </details>
            <Button className="new-client-action" onClick={() => setCreateClient(true)}>+ New client</Button>
            </div>
          </section>
          <section className="form-section">
            <div className="section-heading">
              <h2>Services</h2>
              <span className="muted">
                {lines.length} line{lines.length === 1 ? "" : "s"}
              </span>
            </div>
            <div className="line-items">
              {lines.map((l, i) => (
                <div className="line-item" key={i}>
                  <div className="line-number">
                    {String(i + 1).padStart(2, "0")}
                  </div>
                  <div className="line-fields">
                    <Field
                      label="Description"
                      id={`description-${i}`}
                      value={l.description ?? ""}
                      maxLength={3000}
                      placeholder="What did you work on?"
                      onChange={(e) => line(i, { description: e.target.value })}
                      error={fieldError(`line_items.${i}.description`)}
                    />
                    <div className="line-numbers">
                      <Select
                        className="field"
                        label="Bill by"
                        aria-label={`Billing mode ${i + 1}`}
                        value={l.billing_mode ?? "quantity"}
                        onChange={(next) =>
                          line(i, {
                            billing_mode: (next ?? "") as LineInput["billing_mode"],
                          })
                        }
                        data={[
                          { value: "quantity", label: "Quantity" },
                          { value: "hours", label: "Hours" },
                        ]}
                      />
                      <Field
                        label={
                          l.billing_mode === "hours" ? "Hours" : "Quantity"
                        }
                        id={`quantity-${i}`}
                        inputMode="decimal"
                        error={fieldError(`line_items.${i}.quantity_value`)}
                        value={l.quantity_value ?? ""}
                        onChange={(e) =>
                          line(i, { quantity_value: e.target.value || null })
                        }
                      />
                      <Field
                        label="Rate"
                        id={`rate-${i}`}
                        inputMode="decimal"
                        error={fieldError(`line_items.${i}.unit_rate`)}
                        value={l.unit_rate ?? ""}
                        onChange={(e) =>
                          line(i, { unit_rate: e.target.value || null })
                        }
                      />
                      {tax.enabled && (
                        <Field
                          label="SAC code"
                          id={`sac-${i}`}
                          error={fieldError(`line_items.${i}.sac_code`)}
                          value={l.sac_code ?? ""}
                          onChange={(e) =>
                            line(i, { sac_code: e.target.value || null })
                          }
                        />
                      )}
                      <div className="line-amount">
                        <span>Amount</span>
                        <strong>{money(totals.lines[i])}</strong>
                      </div>
                    </div>
                    <div className="actions line-actions">
                      <Button variant="subtle"
                        className="text-button"
                        disabled={i === 0}
                        onClick={() => {
                          const next = [...lines];
                          [next[i - 1], next[i]] = [next[i], next[i - 1]];
                          edit({ line_items: next });
                        }}
                      >
                        Move up
                      </Button>
                      <Button variant="subtle" color="red"
                        className="text-button destructive"
                        onClick={() =>
                          edit({ line_items: lines.filter((_, j) => j !== i) })
                        }
                      >
                        Remove
                      </Button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
            <Button
              onClick={() =>
                edit({
                  line_items: [
                    ...lines,
                    blankService(),
                  ],
                })
              }
            >
              + Add service
            </Button>
          </section>
          <section className="form-section">
            <h2>Tax & notes</h2>
            <Checkbox className="check" label="Include GST"
                checked={tax.enabled ?? false}
                onChange={(e) => taxEdit({ enabled: e.target.checked, ...(!e.target.checked ? { reverse_charge: false } : {}) })}
              />
            {tax.enabled && (
              <div className="form-grid">
                <Field
                  label="GST rate (%)"
                  inputMode="decimal"
                  error={fieldError("tax.rate")}
                  value={tax.rate ?? ""}
                  onChange={(e) => taxEdit({ rate: e.target.value || null })}
                />
                <Field
                  label="Place of supply (state code)"
                  placeholder="27"
                  error={fieldError("tax.place_of_supply")}
                  value={tax.place_of_supply ?? ""}
                  onChange={(e) =>
                    taxEdit({ place_of_supply: e.target.value || null })
                  }
                />
                <Checkbox className="check" label="Reverse charge"
                    checked={tax.reverse_charge ?? false}
                    onChange={(e) =>
                      taxEdit({ reverse_charge: e.target.checked })
                    }
                  />
              </div>
            )}
            <Textarea className="field" label="Notes"
                aria-label="Notes"
                rows={3}
                value={body.notes ?? ""}
                onChange={(e) => edit({ notes: e.target.value || null })}
                maxLength={10000}
              />
          </section>
          <Button variant="subtle" color="red"
            className="text-button destructive"
            onClick={() => {
              if (!server.current && !dirty) leave();
              else setDiscard(true);
            }}
          >
            {server.current ? "Delete draft" : "Discard invoice"}
          </Button>
        </fieldset>
        <aside className="editor-summary">
          <div className="document-label">
            Draft · no invoice number assigned
          </div>
          <h2>Invoice summary</h2>
          <dl>
            <div>
              <dt>Subtotal</dt>
              <dd>{money(totals.subtotal)}</dd>
            </div>
            <div>
              <dt>GST {tax.reverse_charge ? "(reverse charge)" : ""}</dt>
              <dd>{money(totals.tax)}</dd>
            </div>
            {tax.enabled &&
              issuerState &&
              Object.entries(totals.components)
                .filter(([, value]) => value !== "0.00")
                .map(([name, value]) => (
                  <div key={name}>
                    <dt>{name.toUpperCase()}</dt>
                    <dd>{money(value)}</dd>
                  </div>
                ))}
            <div className="total">
              <dt>Amount due</dt>
              <dd>{money(totals.total)}</dd>
            </div>
          </dl>

          <div className="summary-parties">
            <small>FROM</small>
            <strong>
              {issuer?.display_name || "Billing profile missing"}
            </strong>
            <small>BILL TO</small>
            <strong>
              {client?.display_name ||
                "Select a client"}
            </strong>
          </div>
        </aside>
      </div>
      {editIssuer && issuer && <Modal title="Seller information for this invoice" close={() => setEditIssuer(false)} wide>
        <div className="modal-body">
          <p className="muted">Your saved billing profile stays unchanged.</p>
          <PartyFields value={issuer} fieldErrors={partyErrors("issuer")}
            change={(next) => edit({ overrides: { ...body.overrides, ...issuerChanges(issuer, next as IssuerInput) } })} />
          <h3>Payment details</h3>
          <PaymentFields value={issuer} fieldErrors={partyErrors("issuer")}
            change={(next) => edit({ overrides: { ...body.overrides, ...issuerChanges(issuer, next) } })} />
          <ErrorNotice error={error} />
        </div>
        <footer><Button onClick={() => setEditIssuer(false)}>Done</Button></footer>
      </Modal>}
      {createClient && (
        <ClientForm
          close={() => setCreateClient(false)}
          saved={selectClient}
        />
      )}
      {syncClient && (
        <Confirm
          title="Update the saved client?"
          label="Save to client"
          close={() => setSyncClient(false)}
          action={async () => {
            const client = await api.client(body.client_id!);
            const overrides = body.overrides ?? {};
            const updated = await api.saveClient(
              {
                ...invoiceParty({
                  display_name: client.display_name, legal_name: client.legal_name,
                  entity_type: client.entity_type, contact: client.contact,
                  billing_address: client.billing_address, tax_info: client.tax_info,
                }, overrides, "client"),
              },
              client.id,
            );
            setClients((list) =>
              list.map((c) => (c.id === updated.id ? updated : c)),
            );
          }}
        >
          <p>
            These invoice-specific client details will also be saved to this
            client for future invoices. Issued invoices remain
            unchanged.
          </p>
        </Confirm>
      )}
      {review && (
        <Confirm
          title="Finalize this invoice?"
          dismissible={!pending}
          disabled={!pending && (reviewErrors.length > 0 || setupLoading)}
          wide
          label={pending ? "Retry finalization" : "Finalize invoice"}
          close={() => {
            if (!pending) setReview(false);
          }}
          action={async () => {
            if (conflict) throw new Error("Resolve the draft conflict first.");
            if (!finalCommand.current) {
              const latest = await save();
              if (!latest) throw new Error("Add invoice details before finalizing.");
              const command = { draftId: latest.id, revision: latest.revision, key: crypto.randomUUID() };
              rememberFinalization(account, command);
              finalCommand.current = command;
            }
            const command = finalCommand.current;
            const uncertain = (error: unknown) => error instanceof ApiError
              && (error.code === "CONNECTION_ERROR" || error.status >= 500);
            try {
              let result;
              try {
                result = await api.finalize(
                  command.draftId,
                  command.revision,
                  command.key,
                );
              } catch (e) {
                if (uncertain(e))
                  result = await api.finalize(
                    command.draftId,
                    command.revision,
                    command.key,
                  );
                else throw e;
              }
              if (mounted.current) {
                clearFinalization(account, command.draftId);
                done(result.invoice);
              }
            } catch (e) {
              if (uncertain(e) || (e instanceof ApiError && [401, 403].includes(e.status))) {
                setPending(true);
                throw new Error(
                  "Finalization status is unknown. Retry the original request or reopen this draft to check.",
                );
              }
              clearFinalization(account, command.draftId);
              finalCommand.current = null;
              setPending(false);
              if (e instanceof ApiError && e.code === "FINALIZATION_BLOCKED"
                && e.fields.some((field) => /^(issuer|tax_profile)/.test(field.path))) {
                setReviewErrors(e.fields);
                await continueSetup();
                throw e;
              }
              if (e instanceof ApiError && e.code === "FINALIZATION_BLOCKED")
                setReview(false);
              setError(e);
              throw e;
            }
          }}
        >
          {reviewErrors.length > 0 && !pending && <Alert color="yellow" title={billingIssues.length === reviewErrors.length ? "Complete your billing profile" : "Complete required invoice details"} role="alert">
            <ul>{reviewErrors.map((issue) => <li key={`${issue.path}:${issue.message}`}><strong>{errorLabel(issue.path)}:</strong> {issue.message}</li>)}</ul>
            <div className="actions">
            {billingIssues.length > 0 && <Button loading={setupLoading} onClick={() => void continueSetup()}>Complete billing profile</Button>}
            {billingIssues.length < reviewErrors.length && <Button onClick={fixInvoiceDetails}>Fix invoice details</Button>}
            {body.tax?.enabled && (!taxProfile?.gst?.registered || !taxProfile.gst.gstin) && <Button variant="subtle"
              onClick={() => { taxEdit({ enabled: false, rate: null, reverse_charge: false, place_of_supply: null }); setReview(false); }}>
              Use non-GST invoice
            </Button>}
            </div>
          </Alert>}
          <p>
            Once finalized, the invoice content cannot be edited. A permanent
            number will be assigned.
          </p>
          <div className="review-parties">
            <div>
              <small>From</small>
              <strong>
                {issuer?.display_name ||
                  "Billing profile missing"}
              </strong>
              <p>
                {issuer?.billing_address?.line1}
                <br />
                {issuer?.billing_address?.city}
              </p>
            </div>
            <div>
              <small>Bill to</small>
              <strong>
                {client?.display_name || "Client missing"}
              </strong>
              <p>
                {client?.billing_address?.line1}
                <br />
                {client?.billing_address?.city}
                <br />
                {client?.contact?.email}
              </p>
            </div>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Service</th>
                  <th>Qty / hours</th>
                  <th className="numeric">Amount</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i}>
                    <td>{l.description || "Missing description"}</td>
                    <td>
                      {l.quantity_value}{" "}
                      {l.billing_mode === "hours" ? "hrs" : ""}
                    </td>
                    <td className="numeric">
                      {money(totals.lines[i])}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted">
            Subtotal {money(totals.subtotal)} · GST{" "}
            {money(totals.tax)}
            {tax.reverse_charge ? " (reverse charge)" : ""}
          </p>
          <div className="review-total">{money(totals.total)}</div>
          {body.notes && <p>{body.notes}</p>}
          <p>
            Issued {body.issue_date ?? today()} · {lines.length} service{" "}
            {lines.length === 1 ? "line" : "lines"}
          </p>
        </Confirm>
      )}
      {discard && (
        <Confirm
          title={server.current ? "Delete this draft?" : "Discard this invoice?"}
          destructive
          label={server.current ? "Delete draft" : "Discard invoice"}
          close={() => setDiscard(false)}
          action={async () => {
            if (saving.current) await saving.current;
            if (server.current) await api.deleteDraft(server.current.id);
            leave();
          }}
        >
          <p>
            {server.current ? "This permanently deletes the draft." : "This discards the unsaved invoice."}
            {" "}Your saved clients and billing profile will remain.
          </p>
        </Confirm>
      )}
      {conflict && (
        <Modal
          title="This draft changed elsewhere"
          dismissible={false}
          close={() => {}}
        >
          <div className="modal-body">
            <p>
              Your edits are still here. Both versions changed the same fields.
              Choose which version to keep.
            </p>
            <div className="conflict-versions">
              <details>
                <summary>Your edits</summary>
                <pre>{JSON.stringify(body, null, 2)}</pre>
              </details>
              <details>
                <summary>Latest saved version</summary>
                <pre>{JSON.stringify(draftInput(conflict), null, 2)}</pre>
              </details>
            </div>
          </div>
          <footer>
            <Button
              onClick={() => {
                server.current = conflict;
                saved.current = draftInput(conflict);
                setBody(saved.current);
                setDraft(conflict);
                setConflict(null);
                setError(null);
                setStatus("Saved");
              }}
            >
              Use saved version
            </Button>
            <Button variant="filled"
              className="primary"
              onClick={() => {
                const remote = draftInput(conflict);
                const { merged } = mergeEdits(saved.current, current.current, remote);
                server.current = conflict;
                saved.current = remote;
                current.current = merged;
                setBody(merged);
                setConflict(null);
                setError(null);
                setStatus("Not saved");
                void save().catch(() => {});
              }}
            >
              Keep my edits & save
            </Button>
          </footer>
        </Modal>
      )}
    </>
  );
}
