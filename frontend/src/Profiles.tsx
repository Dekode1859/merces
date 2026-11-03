import { useEffect, useState } from "react";
import type {
  Client,
  ClientInput,
  IssuerInput,
  TaxProfileInput,
  SettingsPatch,
  Branding,
} from "./contracts";
import { api, ApiError, asset, assetUrl, removeAsset } from "./api";
import { ErrorNotice, Field, Modal } from "./ui";

const emptyParty: ClientInput = {
  display_name: "",
  legal_name: null,
  entity_type: "individual",
  billing_address: {
    line1: "",
    line2: null,
    city: "",
    state: "",
    postal_code: "",
    country: "IN",
  },
  contact: { email: null, phone: null, name: null },
  tax_info: { pan: null, gstin: null },
};
export function PartyFields({
  value,
  change,
  errors,
}: {
  value: ClientInput | IssuerInput;
  change: (v: ClientInput | IssuerInput) => void;
  errors?: unknown;
}) {
  const fieldError = (path: string) =>
    errors instanceof ApiError
      ? errors.fields.find((e) => e.path === path)?.message
      : undefined;
  return (
    <>
      <div className="form-grid">
        <Field
          label="Display name"
          value={value.display_name ?? ""}
          required
          maxLength={200}
          onChange={(e) => change({ ...value, display_name: e.target.value })}
          error={fieldError("display_name")}
        />
        <Field
          label="Legal name"
          value={value.legal_name ?? ""}
          onChange={(e) =>
            change({ ...value, legal_name: e.target.value || null })
          }
        />
        <label className="field">
          <span>Entity type</span>
          <select
            value={value.entity_type ?? "individual"}
            onChange={(e) =>
              change({
                ...value,
                entity_type: e.target.value as "individual" | "organization",
              })
            }
          >
            <option value="individual">Individual</option>
            <option value="organization">Organization</option>
          </select>
        </label>
        <Field
          label="Email"
          type="email"
          value={value.contact?.email ?? ""}
          onChange={(e) =>
            change({
              ...value,
              contact: { ...value.contact, email: e.target.value || null },
            })
          }
          error={fieldError("contact.email")}
        />
        <Field
          label="Phone"
          type="tel"
          value={value.contact?.phone ?? ""}
          onChange={(e) =>
            change({
              ...value,
              contact: { ...value.contact, phone: e.target.value || null },
            })
          }
        />
      </div>
      <h3>Billing address</h3>
      <div className="form-grid">
        {(
          ["line1", "line2", "city", "state", "postal_code", "country"] as const
        ).map((key) => (
          <Field
            key={key}
            label={
              {
                line1: "Address line 1",
                line2: "Address line 2",
                city: "City",
                state: "State",
                postal_code: "Postal code",
                country: "Country code",
              }[key]
            }
            value={value.billing_address?.[key] ?? ""}
            onChange={(e) =>
              change({
                ...value,
                billing_address: {
                  ...value.billing_address,
                  [key]: e.target.value,
                },
              })
            }
            error={fieldError(`billing_address.${key}`)}
          />
        ))}
      </div>
    </>
  );
}
export function ClientForm({
  client,
  saved,
  close,
}: {
  client?: Client;
  saved: (c: Client) => void;
  close: () => void;
}) {
  const [value, setValue] = useState<ClientInput>(() =>
      client
        ? {
            display_name: client.display_name,
            legal_name: client.legal_name,
            entity_type: client.entity_type,
            billing_address: client.billing_address,
            contact: client.contact,
            tax_info: client.tax_info,
          }
        : structuredClone(emptyParty),
    ),
    [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>();
  return (
    <Modal title={client ? "Edit client" : "New client"} close={close} wide>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError(null);
          try {
            saved(await api.saveClient(value, client?.id));
            close();
          } catch (e) {
            setError(e);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="modal-body">
          <PartyFields
            value={value}
            change={(v) => setValue(v as ClientInput)}
            errors={error}
          />
          <h3>Tax details</h3>
          <div className="form-grid">
            <Field
              label="PAN"
              value={value.tax_info?.pan ?? ""}
              onChange={(e) =>
                setValue({
                  ...value,
                  tax_info: { ...value.tax_info, pan: e.target.value || null },
                })
              }
            />
            <Field
              label="GSTIN"
              value={value.tax_info?.gstin ?? ""}
              onChange={(e) =>
                setValue({
                  ...value,
                  tax_info: {
                    ...value.tax_info,
                    gstin: e.target.value || null,
                  },
                })
              }
            />
          </div>
          <ErrorNotice error={error} />
        </div>
        <footer>
          <button type="button" onClick={close}>
            Cancel
          </button>
          <button className="primary" disabled={busy}>
            {busy ? "Saving…" : "Save client"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
export function Profile({ changed }: { changed: () => void }) {
  const [value, setValue] = useState<IssuerInput>({
      display_name: "",
      billing_address: emptyParty.billing_address,
      contact: { email: null, phone: null },
      payment_details: {},
      branding: {},
    }),
    [tax, setTax] = useState<TaxProfileInput>({
      country: "IN",
      tax_registration_type: "unregistered",
      pan: null,
      gst: {
        registered: false,
        gstin: null,
        default_tax_rate: null,
        reverse_charge_applicable_by_default: false,
      },
    }),
    [name, setName] = useState(""),
    [error, setError] = useState<unknown>(),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState(""),
    [loaded, setLoaded] = useState(false);
  async function load() {
    setError(null);
    const results = await Promise.allSettled([
      api.issuer(),
      api.tax(),
      api.me(),
    ]);
    let failed = false;
    for (let i = 0; i < results.length; i++) {
      const r = results[i];
      if (r.status === "fulfilled") {
        if (i === 0) {
          const p = r.value as Awaited<ReturnType<typeof api.issuer>>;
          setValue({
            display_name: p.display_name,
            legal_name: p.legal_name,
            entity_type: p.entity_type,
            billing_address: p.billing_address,
            contact: p.contact,
            payment_details: p.payment_details,
            branding: p.branding,
            default_template_id: p.default_template_id,
          });
        }
        if (i === 1) {
          const p = r.value as Awaited<ReturnType<typeof api.tax>>;
          setTax({
            country: p.country,
            tax_registration_type: p.tax_registration_type,
            pan: p.pan,
            gst: p.gst,
          });
        }
        if (i === 2)
          setName(
            (r.value as Awaited<ReturnType<typeof api.me>>).display_name ?? "",
          );
      } else if (!(
        r.reason instanceof ApiError &&
        /NOT_FOUND|PROFILE_NOT_FOUND/.test(r.reason.code)
      )) {
        setError(r.reason);
        failed = true;
      }
    }
    setLoaded(!failed);
  }
  useEffect(() => {
    void Promise.resolve().then(load);
  }, []);
  async function upload(file: File | undefined, purpose: "logo" | "signature") {
    if (!file) return;
    if (
      !["image/png", "image/jpeg"].includes(file.type) ||
      file.size > 5 * 1024 * 1024
    ) {
      setError(new Error("Use a PNG or JPEG up to 5 MiB."));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const id = await asset(file, purpose);
      setValue((v) => ({
        ...v,
        branding: { ...v.branding, [`${purpose}_asset_id`]: id },
      }));
      setMessage("Image uploaded. Save billing profile to apply it.");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <header className="page-header">
        <div>
          <h1>Your profile</h1>
          <p className="muted">
            The details your clients see on every invoice.
          </p>
        </div>
      </header>
      <ErrorNotice error={error} retry={() => void load()} />
      {!loaded && !error && <p role="status">Loading billing profile…</p>}
      {loaded && (
        <form
          className="settings-form"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError(null);
            setMessage("");
            try {
              await api.account(name);
              await api.saveIssuer(value);
              setMessage("Account and billing profile saved.");
              await api.saveTax(tax);
              setMessage("Billing and tax profiles saved.");
              changed();
            } catch (e) {
              setError(e);
            } finally {
              setBusy(false);
            }
          }}
        >
          <section className="form-section">
            <h2>Account</h2>
            <Field
              label="Your name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </section>
          <section className="form-section">
            <h2>Billing profile</h2>
            <PartyFields
              value={value}
              change={(v) => setValue(v as IssuerInput)}
              errors={error}
            />
          </section>
          <section className="form-section">
            <h2>Tax registration</h2>
            <label className="check">
              <input
                type="checkbox"
                checked={tax.gst?.registered ?? false}
                onChange={(e) =>
                  setTax({
                    ...tax,
                    tax_registration_type: e.target.checked
                      ? "gst_registered"
                      : "unregistered",
                    gst: { ...tax.gst, registered: e.target.checked },
                  })
                }
              />{" "}
              GST registered
            </label>
            <div className="form-grid">
              <Field
                label="PAN"
                value={tax.pan ?? ""}
                onChange={(e) =>
                  setTax({ ...tax, pan: e.target.value || null })
                }
              />
              {tax.gst?.registered && (
                <>
                  <Field
                    label="GSTIN"
                    value={tax.gst.gstin ?? ""}
                    onChange={(e) =>
                      setTax({
                        ...tax,
                        gst: { ...tax.gst, gstin: e.target.value || null },
                      })
                    }
                  />
                  <Field
                    label="Default GST rate (%)"
                    value={tax.gst.default_tax_rate ?? ""}
                    onChange={(e) =>
                      setTax({
                        ...tax,
                        gst: {
                          ...tax.gst,
                          default_tax_rate: e.target.value || null,
                        },
                      })
                    }
                  />
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={
                        tax.gst.reverse_charge_applicable_by_default ?? false
                      }
                      onChange={(e) =>
                        setTax({
                          ...tax,
                          gst: {
                            ...tax.gst,
                            reverse_charge_applicable_by_default:
                              e.target.checked,
                          },
                        })
                      }
                    />{" "}
                    Reverse charge by default
                  </label>
                </>
              )}
            </div>
          </section>
          <section className="form-section">
            <h2>Payment details</h2>
            <div className="form-grid">
              {(
                [
                  "account_name",
                  "bank_name",
                  "account_number",
                  "ifsc",
                  "upi_id",
                  "swift_code",
                  "international_payment_notes",
                ] as const
              ).map((key) => (
                <Field
                  key={key}
                  label={
                    {
                      account_name: "Account holder",
                      bank_name: "Bank name",
                      account_number: "Account number",
                      ifsc: "IFSC",
                      upi_id: "UPI ID",
                      swift_code: "SWIFT code",
                      international_payment_notes:
                        "International payment notes",
                    }[key]
                  }
                  value={value.payment_details?.[key] ?? ""}
                  onChange={(e) =>
                    setValue({
                      ...value,
                      payment_details: {
                        ...value.payment_details,
                        [key]: e.target.value || null,
                      },
                    })
                  }
                />
              ))}
            </div>
          </section>
          <section className="form-section">
            <h2>Branding</h2>
            <div className="form-grid">
              {(["logo", "signature"] as const).map((purpose) => {
                const key = `${purpose}_asset_id` as keyof Branding,
                  id = value.branding?.[key];
                return (
                  <div className="field" key={purpose}>
                    <label htmlFor={purpose}>
                      {purpose === "logo" ? "Logo" : "Signature"} · PNG/JPEG, up
                      to 5 MiB
                    </label>
                    {id && (
                      <img
                        className="asset-preview"
                        src={assetUrl(id)}
                        alt={purpose}
                      />
                    )}
                    <input
                      id={purpose}
                      type="file"
                      accept="image/png,image/jpeg"
                      disabled={busy}
                      onChange={(e) =>
                        void upload(e.target.files?.[0], purpose)
                      }
                    />
                    {id && (
                      <button
                        type="button"
                        onClick={async () => {
                          try {
                            const branding = { ...value.branding, [key]: null };
                            await api.saveIssuer({ ...value, branding });
                            setValue({ ...value, branding });
                            await removeAsset(id);
                            setMessage("Image removed.");
                          } catch (e) {
                            setError(e);
                          }
                        }}
                      >
                        Remove {purpose}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
          <div className="actions">
            <button className="primary" disabled={busy || !loaded}>
              {busy ? "Saving…" : "Save billing profile"}
            </button>
            <span role="status">{message}</span>
          </div>
        </form>
      )}
    </>
  );
}
export function Settings({ changed }: { changed: () => void }) {
  const [value, setValue] = useState<SettingsPatch | null>(null),
    [error, setError] = useState<unknown>(),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  async function load() {
    try {
      const p = await api.settings();
      setValue({
        locale: p.locale,
        currency: p.currency,
        date_format: p.date_format,
        timezone: p.timezone,
        default_invoice_template_id: p.default_invoice_template_id,
        draft_retention: p.draft_retention,
      });
      setError(null);
    } catch (e) {
      setError(e);
    }
  }
  useEffect(() => {
    void Promise.resolve().then(load);
  }, []);
  return (
    <>
      <header className="page-header">
        <h1>Settings</h1>
      </header>
      <ErrorNotice error={error} retry={() => void load()} />
      {value && (
        <form
          className="settings-form"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setMessage("");
            try {
              await api.saveSettings(value);
              setMessage("Settings saved.");
              changed();
              setError(null);
            } catch (e) {
              setError(e);
            } finally {
              setBusy(false);
            }
          }}
        >
          <section className="form-section">
            <h2>Invoice defaults</h2>
            <div className="form-grid">
              <Field
                label="Locale"
                value={value.locale ?? ""}
                onChange={(e) => setValue({ ...value, locale: e.target.value })}
              />
              <label className="field">
                <span>Currency</span>
                <select
                  value={value.currency}
                  onChange={(e) =>
                    setValue({
                      ...value,
                      currency: e.target.value as SettingsPatch["currency"],
                    })
                  }
                >
                  {["INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD"].map(
                    (c) => (
                      <option key={c}>{c}</option>
                    ),
                  )}
                </select>
              </label>
              <Field
                label="Timezone"
                value={value.timezone ?? ""}
                onChange={(e) =>
                  setValue({ ...value, timezone: e.target.value })
                }
              />
              <label className="field">
                <span>Date format</span>
                <select
                  value={value.date_format}
                  onChange={(e) =>
                    setValue({
                      ...value,
                      date_format: e.target
                        .value as SettingsPatch["date_format"],
                    })
                  }
                >
                  {["DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"].map((f) => (
                    <option key={f}>{f}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Invoice template</span>
                <select value="standard-v1" onChange={() => {}}>
                  <option value="standard-v1">Standard</option>
                </select>
              </label>
            </div>
          </section>

          <div className="actions">
            <button className="primary" disabled={busy}>
              {busy ? "Saving…" : "Save settings"}
            </button>
            <span role="status">{message}</span>
          </div>
        </form>
      )}
    </>
  );
}
