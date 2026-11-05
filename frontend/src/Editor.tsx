import { useEffect, useEffectEvent, useRef, useState } from "react";
import type {
  Client,
  Draft,
  DraftInput,
  Invoice,
  InvoiceTax,
  LineInput,
  IssuerInput,
  ClientInput,
} from "./contracts";
import { api, ApiError } from "./api";
import { ClientFields, ClientForm } from "./Profiles";
import { ClientSelect } from "./ClientSelect";
import { blankService, calculate, draftInput, meaningfulNewInvoice } from "./invoice-model";
import { Confirm, ErrorNotice, Field, Modal } from "./ui";
import { useFormats } from "./format";

export type EditorSeed = { input: DraftInput; issuer: IssuerInput | null; client: Client | null };

const clientOverridePaths = [
  "entity_type", "display_name", "legal_name", "contact.name", "contact.email",
  "contact.phone", "billing_address.line1", "billing_address.line2",
  "billing_address.city", "billing_address.state", "billing_address.postal_code",
  "billing_address.country", "tax_info.pan", "tax_info.gstin",
] as const;

function invoiceClient(client: ClientInput, overrides: DraftInput["overrides"]): ClientInput {
  const result = structuredClone(client);
  for (const path of clientOverridePaths) {
    const key = `client.${path}`;
    if (!Object.hasOwn(overrides ?? {}, key)) continue;
    const parts = path.split(".");
    let target = result as unknown as Record<string, unknown>;
    for (const part of parts.slice(0, -1)) {
      target = (target[part] ??= {}) as Record<string, unknown>;
    }
    target[parts.at(-1)!] = overrides![key];
  }
  return result;
}

export function Editor({
  initial,
  seed,
  persisted,
  done,
  leave,
  onDirty,
  profile,
}: {
  onDirty: (v: boolean) => void;
  profile: () => void;
  initial: Draft | null;
  seed?: EditorSeed;
  persisted?: (id: string) => void;
  done: (i: Invoice) => void;
  leave: () => void;
}) {
  const { money, today } = useFormats();
  const [body, setBody] = useState<DraftInput>(() => {
      const input = initial ? draftInput(initial) : seed!.input;
      return { ...input, line_items: input.line_items?.length ? input.line_items : [blankService()] };
    }),
    [draft, setDraft] = useState(initial),
    [clients, setClients] = useState<Client[]>(seed?.client ? [seed.client] : []),
    [issuerState, setIssuerState] = useState<string>(),
    [error, setError] = useState<unknown>(),
    [status, setStatus] = useState(initial ? "Saved" : "Not saved"),
    [review, setReview] = useState(false),
    [createClient, setCreateClient] = useState(false),
    [syncClient, setSyncClient] = useState(false),
    [discard, setDiscard] = useState(false),
    [conflict, setConflict] = useState<Draft | null>(null),
    [pending, setPending] = useState(false);
  const current = useRef(body),
    saved = useRef(body),
    defaults = useRef(body),
    server = useRef(initial),
    saving = useRef<Promise<Draft> | null>(null),
    mounted = useRef(true),
    finalKey = useRef<string | null>(null),
    copyBody = JSON.stringify(body);
  current.current = body;
  const dirty = server.current
    ? JSON.stringify(body) !== JSON.stringify(saved.current)
    : meaningfulNewInvoice(body, defaults.current);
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
    if (!initial?.client_id) return;
    let active = true;
    api
      .client(initial.client_id)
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
  }, [initial?.client_id]);
  useEffect(() => {
    let active = true;
    api
      .tax()
      .then((t) => {
        if (active) setIssuerState(t.gst?.gstin?.slice(0, 2));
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
          const latest = await api.draft(server.current.id),
            remote = draftInput(latest);
          const local = current.current;
          const keys = Object.keys(local) as Array<keyof DraftInput>;
          const changed = keys.filter(
            (k) => JSON.stringify(local[k]) !== JSON.stringify(base[k]),
          );
          const overlaps = changed.filter(
            (k) =>
              JSON.stringify(remote[k]) !== JSON.stringify(base[k]) &&
              JSON.stringify(remote[k]) !== JSON.stringify(local[k]),
          );
          if (!overlaps.length) {
            const merged = { ...remote };
            for (const key of changed)
              Object.assign(merged, { [key]: local[key] });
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
  const issuer = draft?.resolved_issuer ?? seed?.issuer;
  const masterClient = body.client_id
    ? clients.find((client) => client.id === body.client_id)
      ?? (draft?.client_id === body.client_id ? draft.resolved_client : seed?.client)
    : null;
  const client = masterClient ? invoiceClient(masterClient, body.overrides) : null;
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
  const fieldError = (path: string) =>
    error instanceof ApiError
      ? error.fields.find((e) => e.path === path)?.message
      : undefined;
  return (
    <>
      <header className="page-header">
        <div>
          <button
            className="text-button"
            onClick={() => {
              if (!dirty || window.confirm("Leave with unsaved changes?"))
                leave();
            }}
          >
            ← Invoices
          </button>
          <h1>New invoice</h1>
        </div>
        <div className="actions">
          <span
            className={`save-status ${dirty ? "unsaved" : ""}`}
            role="status"
          >
            {status}
          </span>
          <button
            onClick={() => void save().catch(() => {})}
            disabled={!dirty || pending}
          >
            Save draft
          </button>
          <button
            className="primary"
            disabled={!!conflict || pending || status === "Saving…" || (!server.current && !dirty)}
            onClick={async () => {
              try {
                await save();
                if (
                  JSON.stringify(current.current) !==
                  JSON.stringify(saved.current)
                ) {
                  await save();
                }
                setReview(true);
              } catch {}
            }}
          >
            Review invoice <span aria-hidden="true">→</span>
          </button>
        </div>
      </header>
      <ErrorNotice error={error} />
      {pending && <button onClick={leave}>Return to invoices</button>}
      <div className="editor-layout">
        <fieldset className="editor-form" disabled={pending}>
          <section className="form-section">
            <h2>Invoice details</h2>
            <div className="form-grid">
              <ClientSelect
                selectedId={body.client_id ?? null}
                selectedName={
                  clients.find((client) => client.id === body.client_id)
                    ?.display_name ??
                  draft?.resolved_client?.display_name ??
                  "Loading client…"
                }
                error={fieldError("client_id")}
                onChange={(client) => {
                  if (client)
                    setClients((list) => [
                      ...list.filter((saved) => saved.id !== client.id),
                      client,
                    ]);
                  edit({ client_id: client?.id ?? null, overrides: {} });
                }}
              />
              <div className="field inline-action">
                <button onClick={() => setCreateClient(true)}>
                  + New client
                </button>
              </div>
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
            <details className="client-details" open key={body.client_id ?? "no-client"}>
              <summary>Client information</summary>
              {!body.client_id ? <p className="muted">Select a client to see their billing details.</p> : <>
              <p className="muted">
                These changes apply to this invoice. The saved client stays
                unchanged.
              </p>
              {client && <ClientFields
                value={client}
                fieldErrors={error instanceof ApiError ? Object.fromEntries(error.fields.map((field) => [
                  field.path.replace(/^client\./, ""), field.message,
                ])) : undefined}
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
              <button
                disabled={
                  !body.client_id ||
                  !Object.keys(body.overrides ?? {}).some((k) =>
                    k.startsWith("client."),
                  )
                }
                onClick={() => setSyncClient(true)}
              >
                Save these changes to client
              </button>
              </>}
            </details>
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
                      <label className="field">
                        <span>Bill by</span>
                        <select
                          aria-label={`Billing mode ${i + 1}`}
                          value={l.billing_mode ?? "quantity"}
                          onChange={(e) =>
                            line(i, {
                              billing_mode: e.target
                                .value as LineInput["billing_mode"],
                            })
                          }
                        >
                          <option value="quantity">Quantity</option>
                          <option value="hours">Hours</option>
                        </select>
                      </label>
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
                      <button
                        className="text-button"
                        disabled={i === 0}
                        onClick={() => {
                          const next = [...lines];
                          [next[i - 1], next[i]] = [next[i], next[i - 1]];
                          edit({ line_items: next });
                        }}
                      >
                        Move up
                      </button>
                      <button
                        className="text-button destructive"
                        onClick={() =>
                          edit({ line_items: lines.filter((_, j) => j !== i) })
                        }
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
            <button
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
            </button>
          </section>
          <section className="form-section">
            <h2>Tax & notes</h2>
            <label className="check">
              <input
                type="checkbox"
                checked={tax.enabled ?? false}
                onChange={(e) => taxEdit({ enabled: e.target.checked })}
              />{" "}
              Include GST
            </label>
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
                <label className="check">
                  <input
                    type="checkbox"
                    checked={tax.reverse_charge ?? false}
                    onChange={(e) =>
                      taxEdit({ reverse_charge: e.target.checked })
                    }
                  />{" "}
                  Reverse charge
                </label>
              </div>
            )}
            <label className="field">
              <span>Notes</span>
              <textarea
                aria-label="Notes"
                rows={3}
                value={body.notes ?? ""}
                onChange={(e) => edit({ notes: e.target.value || null })}
                maxLength={10000}
              />
            </label>
          </section>
          <button
            className="text-button destructive"
            onClick={() => {
              if (!server.current && !dirty) leave();
              else setDiscard(true);
            }}
          >
            {server.current ? "Delete draft" : "Discard invoice"}
          </button>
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
            <button className="text-button" onClick={profile}>
              Edit billing profile
            </button>
            <small>BILL TO</small>
            <strong>
              {body.overrides?.["client.display_name"] ||
                clients.find((c) => c.id === body.client_id)?.display_name ||
                "Select a client"}
            </strong>
          </div>
        </aside>
      </div>
      {createClient && (
        <ClientForm
          close={() => setCreateClient(false)}
          saved={(client) => {
            setClients((current) => [...current, client]);
            edit({ client_id: client.id, overrides: {} });
          }}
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
                ...invoiceClient({
                  display_name: client.display_name, legal_name: client.legal_name,
                  entity_type: client.entity_type, contact: client.contact,
                  billing_address: client.billing_address, tax_info: client.tax_info,
                }, overrides),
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
          wide
          label={pending ? "Check finalization" : "Finalize invoice"}
          close={() => {
            if (!pending) setReview(false);
          }}
          action={async () => {
            if (conflict) throw new Error("Resolve the draft conflict first.");
            const latest = await save();
            if (!latest) throw new Error("Add invoice details before finalizing.");
            finalKey.current ??= crypto.randomUUID();
            try {
              let result;
              try {
                result = await api.finalize(
                  latest.id,
                  latest.revision,
                  finalKey.current,
                );
              } catch (e) {
                if (e instanceof ApiError && e.code === "CONNECTION_ERROR")
                  result = await api.finalize(
                    latest.id,
                    latest.revision,
                    finalKey.current,
                  );
                else throw e;
              }
              done(result.invoice);
            } catch (e) {
              if (e instanceof ApiError && e.code === "CONNECTION_ERROR") {
                setPending(true);
                throw new Error(
                  "Finalization status is unknown. Check again using the same request; no new invoice will be created.",
                );
              }
              finalKey.current = null;
              if (e instanceof ApiError && e.code === "FINALIZATION_BLOCKED")
                setReview(false);
              setError(e);
              throw e;
            }
          }}
        >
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
            <button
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
            </button>
            <button
              className="primary"
              onClick={() => {
                const remote = draftInput(conflict);
                const merged = { ...remote };
                for (const key of Object.keys(current.current) as Array<
                  keyof DraftInput
                >) {
                  if (
                    JSON.stringify(current.current[key]) !==
                    JSON.stringify(saved.current[key])
                  )
                    Object.assign(merged, { [key]: current.current[key] });
                }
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
            </button>
          </footer>
        </Modal>
      )}
    </>
  );
}
