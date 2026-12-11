import { useForm } from "@mantine/form";
import { Button, Checkbox, FileInput, Select, Stack, Text } from "@mantine/core";
import { useContext, useEffect, useId, useState } from "react";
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
import { billingProfileErrors, validateTaxProfile } from "./profile-validation";
import { IndiaLocationFields } from "./IndiaLocationFields";
import { WorkspacePreferences } from "./preferences";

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
  fieldErrors,
  clientContact = false,
}: {
  value: ClientInput | IssuerInput;
  change: (v: ClientInput | IssuerInput) => void;
  errors?: unknown;
  fieldErrors?: Record<string, string>;
  clientContact?: boolean;
}) {
  const fieldError = (path: string) =>
    fieldErrors?.[path] ??
    (errors instanceof ApiError
      ? errors.fields.find((e) => e.path === path)?.message
      : undefined);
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
          maxLength={200}
          value={value.legal_name ?? ""}
          onChange={(e) =>
            change({ ...value, legal_name: e.target.value || null })
          }
        />
        <Select
          className="field"
          label="Entity type"
          value={value.entity_type ?? "individual"}
          onChange={(next) =>
            change({
              ...value,
              entity_type: (next ?? "") as "individual" | "organization",
            })
          }
          data={[
            { value: "individual", label: "Individual" },
            { value: "organization", label: "Organization" },
          ]}
        />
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
        {clientContact && <Field label="Contact person"
          value={(value as ClientInput).contact?.name ?? ""} maxLength={200}
          error={fieldError("contact.name")}
          onChange={(event) => change({ ...(value as ClientInput), contact: { ...value.contact, name: event.target.value || null } })} />}
        <Field
          label="Phone"
          type="tel"
          maxLength={50}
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
          ["line1", "line2"] as const
        ).map((key) => (
          <Field
            key={key}
            label={
              {
                line1: "Address line 1",
                line2: "Address line 2",
              }[key]
            }
            value={value.billing_address?.[key] ?? ""}
            maxLength={200}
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
        <IndiaLocationFields
          address={value.billing_address ?? {}}
          change={(billing_address) => change({ ...value, billing_address })}
          errors={fieldErrors ?? (errors instanceof ApiError
            ? Object.fromEntries(errors.fields.map((field) => [field.path, field.message])) : undefined)}
        />
        <Field label="Postal code" maxLength={30}
          value={value.billing_address?.postal_code ?? ""}
          onChange={(event) => change({ ...value, billing_address: { ...value.billing_address, postal_code: event.target.value } })}
          error={fieldError("billing_address.postal_code")} />
        <Field label="Country code" required pattern="[A-Z]{2}"
          formatMessage="Use a two-letter uppercase country code, such as IN."
          value={value.billing_address?.country ?? "IN"}
          onChange={(event) => change({ ...value, billing_address: { ...value.billing_address, country: event.target.value } })}
          error={fieldError("billing_address.country")} />
      </div>
    </>
  );
}
export function ClientFields({ value, change, errors, fieldErrors }: {
  value: ClientInput;
  change: (value: ClientInput) => void;
  errors?: unknown;
  fieldErrors?: Record<string, string>;
}) {
  const fieldError = (path: string) => fieldErrors?.[path]
    ?? (errors instanceof ApiError ? errors.fields.find((field) => field.path === path)?.message : undefined);
  return <>
    <PartyFields clientContact value={value} change={(next) => change(next as ClientInput)} errors={errors} fieldErrors={fieldErrors} />
    <h3>Tax details</h3>
    <div className="form-grid">
      {(["pan", "gstin"] as const).map((key) => <Field key={key} label={key.toUpperCase()}
        value={value.tax_info?.[key] ?? ""} error={fieldError(`tax_info.${key}`)}
        onChange={(event) => change({ ...value, tax_info: { ...value.tax_info, [key]: event.target.value || null } })} />)}
    </div>
  </>;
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
  // Controlled values keep the shared party/address fields in sync as a group.
  const form = useForm<ClientInput>({
    mode: "controlled",
    initialValues: client ? {
      display_name: client.display_name,
      legal_name: client.legal_name,
      entity_type: client.entity_type,
      billing_address: client.billing_address,
      contact: client.contact,
      tax_info: client.tax_info,
    } : structuredClone(emptyParty),
  });
  const [error, setError] = useState<unknown>();
  return (
    <Modal title={client ? "Edit client" : "New client"} close={close} dismissible={!form.submitting} wide>
      <form
        onSubmit={form.onSubmit(async (value) => {
          setError(null);
          try {
            saved(await api.saveClient(value, client?.id));
            close();
          } catch (error) {
            setError(error);
          }
        })}
      >
        <div className="modal-body">
          <ClientFields value={form.values} change={form.setValues} errors={error} />
          <ErrorNotice error={error} />
        </div>
        <footer>
          <Button type="button" disabled={form.submitting} onClick={close}>
            Cancel
          </Button>
          <Button variant="filled" type="submit" className="primary" loading={form.submitting}>
            Save client
          </Button>
        </footer>
      </form>
    </Modal>
  );
}
export function PaymentFields({ value, change, fieldErrors }: {
  value: IssuerInput;
  change: (value: IssuerInput) => void;
  fieldErrors?: Record<string, string>;
}) {
  const labels = {
    account_name: "Account holder", bank_name: "Bank name", account_number: "Account number",
    ifsc: "IFSC", upi_id: "UPI ID", swift_code: "SWIFT code", international_payment_notes: "International payment notes",
  };
  return <div className="form-grid">
    {(Object.keys(labels) as Array<keyof typeof labels>).map((key) => <Field key={key}
      label={labels[key]} value={value.payment_details?.[key] ?? ""}
      maxLength={key === "international_payment_notes" ? 1000 : 200}
      error={fieldErrors?.[`payment_details.${key}`]}
      onChange={(event) => change({ ...value, payment_details: { ...value.payment_details, [key]: event.target.value || null } })} />)}
  </div>;
}

export function Profile({ changed, continueInvoice, dismissOnboarding }: {
  changed: () => void;
  continueInvoice?: () => void;
  dismissOnboarding?: () => void;
}) {
  const formId = useId();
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
    [fieldErrors, setFieldErrors] = useState<Record<string, string>>({}),
    [checkedTaxFields, setCheckedTaxFields] = useState<Record<string, boolean>>({}),
    [loaded, setLoaded] = useState(false);
  function taxError(path: string) {
    return (checkedTaxFields[path] ? validateTaxProfile(tax)[path] : undefined)
      || fieldErrors[path];
  }
  function checkTaxField(path: string) {
    setCheckedTaxFields((fields) => ({ ...fields, [path]: true }));
  }
  function editTax(next: TaxProfileInput, path: string) {
    setTax(next);
    setFieldErrors((errors) => ({ ...errors, [path]: "" }));
  }
  function focusInvalid(form: HTMLFormElement) {
    requestAnimationFrame(() => {
      form.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
    });
  }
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
  const submit = (
    <Button variant="filled" type="submit" form={formId} className="primary" loading={busy} disabled={!loaded}>
      {busy ? "Saving…" : continueInvoice ? "Save and continue invoice" : "Save billing profile"}
    </Button>
  );
  const fields = (
    <>
      {!loaded && <ErrorNotice error={error} retry={() => void load()} />}
      {!loaded && !error && <p role="status">Loading billing profile…</p>}
      {loaded && (
        <form
          id={formId}
          className="settings-form"
          onSubmit={async (e) => {
            e.preventDefault();
            if (busy) return;
            const form = e.currentTarget;
            setError(null);
            setMessage("");
            const errors = { ...validateTaxProfile(tax), ...(continueInvoice ? billingProfileErrors(value) : {}) };
            if (dismissOnboarding && !value.display_name?.trim()) {
              errors.display_name = "Enter your billing name.";
            }
            setCheckedTaxFields({
              pan: true,
              "gst.gstin": true,
              "gst.default_tax_rate": true,
            });
            setFieldErrors(errors);
            if (Object.keys(errors).length) {
              focusInvalid(form);
              return;
            }
            setBusy(true);
            let saving: "account" | "issuer" | "tax" = "account";
            try {
              await api.account(name);
              changed();
              saving = "issuer";
              await api.saveIssuer(value);
              saving = "tax";
              const savedTax = {
                ...tax,
                pan: tax.pan?.trim() || null,
                gst: {
                  ...tax.gst,
                  gstin: tax.gst?.registered ? tax.gst.gstin?.trim() || null : null,
                  default_tax_rate: tax.gst?.registered
                    ? tax.gst.default_tax_rate?.trim() || null : null,
                },
              };
              await api.saveTax(savedTax);
              setTax(savedTax);
              setMessage("Billing and tax profiles saved.");
              changed();
              continueInvoice?.();
              dismissOnboarding?.();
            } catch (e) {
              if (e instanceof ApiError && e.fields.length) {
                setFieldErrors(Object.fromEntries(e.fields.map((field) => [
                  saving === "account" ? "name" : field.path, field.message,
                ])));
                setError(new Error("Correct the highlighted fields, then save again."));
                focusInvalid(form);
              } else setError(e);
            } finally {
              setBusy(false);
            }
          }}
          onChange={(event) => {
            if (event.target instanceof HTMLInputElement && event.target.type === "file") return;
            setMessage("");
            setError(null);
          }}
        >
          <section className="form-section">
            <h2>Account</h2>
            <Field
              label="Your name"
              value={name}
              maxLength={200}
              error={fieldErrors.name}
              onChange={(e) => {
                setName(e.target.value);
                setFieldErrors((errors) => ({ ...errors, name: "" }));
              }}
            />
          </section>
          <section className="form-section">
            <h2>Billing profile</h2>
            <PartyFields
              value={value}
              change={(v) => {
                setValue(v as IssuerInput);
                setFieldErrors({});
              }}
              fieldErrors={fieldErrors}
            />
          </section>
          <section className="form-section">
            <h2>Tax registration</h2>
            <Checkbox className="check" label="GST registered"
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
              />
            <div className="form-grid">
              <Field
                label="PAN"
                value={tax.pan ?? ""}
                error={taxError("pan")}
                onBlur={() => checkTaxField("pan")}
                onChange={(e) =>
                  editTax({ ...tax, pan: e.target.value || null }, "pan")
                }
              />
              {tax.gst?.registered && (
                <>
                  <Field
                    label="GSTIN"
                    value={tax.gst.gstin ?? ""}
                    error={taxError("gst.gstin")}
                    onBlur={() => checkTaxField("gst.gstin")}
                    onChange={(e) =>
                      editTax({
                        ...tax,
                        gst: { ...tax.gst, gstin: e.target.value || null },
                      }, "gst.gstin")
                    }
                  />
                  <Field
                    label="Default GST rate (%)"
                    value={tax.gst.default_tax_rate ?? ""}
                    error={taxError("gst.default_tax_rate")}
                    onBlur={() => checkTaxField("gst.default_tax_rate")}
                    onChange={(e) =>
                      editTax({
                        ...tax,
                        gst: {
                          ...tax.gst,
                          default_tax_rate: e.target.value || null,
                        },
                      }, "gst.default_tax_rate")
                    }
                  />
                  <Checkbox className="check" label="Reverse charge by default"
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
                    />
                </>
              )}
            </div>
          </section>
          <section className="form-section">
            <h2>Payment details</h2>
            <PaymentFields value={value} fieldErrors={fieldErrors}
              change={(next) => { setValue(next); setFieldErrors({}); }} />
          </section>
          <section className="form-section">
            <h2>Branding</h2>
            <div className="form-grid">
              {(["logo", "signature"] as const).map((purpose) => {
                const key = `${purpose}_asset_id` as keyof Branding,
                  id = value.branding?.[key];
                return (
                  <div className="field" key={purpose}>
                    {id && (
                      <img
                        className="asset-preview"
                        src={assetUrl(id)}
                        alt={purpose}
                      />
                    )}
                    <FileInput
                      label={purpose === "logo" ? "Logo" : "Signature"}
                      description="PNG/JPEG, up to 5 MiB"
                      placeholder="Choose an image"
                      accept="image/png,image/jpeg"
                      fileInputProps={{ id: purpose }}
                      disabled={busy}
                      value={null}
                      onChange={(file) => void upload(file ?? undefined, purpose)}
                    />
                    {id && (
                      <Button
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
                      </Button>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
          {!dismissOnboarding && <ErrorNotice error={error} />}
          <div className="actions">
            {!dismissOnboarding && submit}
            <span role="status">{message}</span>
          </div>
        </form>
      )}
    </>
  );
  if (dismissOnboarding) {
    return (
      <Modal title="Set up your billing profile" close={dismissOnboarding} dismissible={!busy} wide>
        <Stack className="modal-body" gap="md">
          <Text size="sm" c="dimmed">Add the billing details your clients will see on invoices. You can edit them later in Profile.</Text>
          {fields}
        </Stack>
        <footer className="billing-setup-actions">
          {loaded && Boolean(error) && <div className="billing-setup-error"><ErrorNotice error={error} /></div>}
          <Button variant="subtle" onClick={dismissOnboarding} disabled={busy}>Set up later</Button>
          {submit}
        </footer>
      </Modal>
    );
  }
  return (
    <>
      <header className="page-header">
        <div>
          <h1>Your profile</h1>
          <p className="muted">The details your clients see on every invoice.</p>
        </div>
      </header>
      {fields}
    </>
  );
}
export function Settings({ changed }: { changed: () => void }) {
  const savedTheme = useContext(WorkspacePreferences).ui_preferences?.theme ?? "system";
  const [previousTheme, setPreviousTheme] = useState(savedTheme);
  const [value, setValue] = useState<SettingsPatch | null>(null),
    [error, setError] = useState<unknown>(),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  if (previousTheme !== savedTheme) {
    setPreviousTheme(savedTheme);
    setValue((current) => current ? { ...current, ui_preferences: { ...current.ui_preferences, theme: savedTheme } } : current);
  }
  async function load() {
    try {
      const p = await api.settings();
      setValue({
        locale: p.locale,
        date_format: p.date_format,
        timezone: p.timezone,
        default_invoice_template_id: p.default_invoice_template_id,
        draft_retention: p.draft_retention,
        ui_preferences: p.ui_preferences,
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
            <h2>Appearance</h2>
            <Select className="field" label="Theme" value={value.ui_preferences?.theme ?? "system"}
              data={[{ value: "system", label: "System" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]}
              onChange={(next) => setValue({ ...value, ui_preferences: { ...value.ui_preferences, theme: next as "system" | "light" | "dark" } })} />
          </section>
          <section className="form-section">
            <h2>Invoice defaults</h2>
            <div className="form-grid">
              <Field
                label="Locale"
                value={value.locale ?? ""}
                onChange={(e) => setValue({ ...value, locale: e.target.value })}
              />
              <Field
                label="Timezone"
                value={value.timezone ?? ""}
                onChange={(e) =>
                  setValue({ ...value, timezone: e.target.value })
                }
              />
              <Select
                className="field"
                label="Date format"
                value={value.date_format}
                onChange={(next) =>
                  setValue({
                    ...value,
                    date_format: (next ?? "") as SettingsPatch["date_format"],
                  })
                }
                data={["DD/MM/YYYY", "MM/DD/YYYY", "YYYY-MM-DD"]}
              />
              <Select
                className="field"
                label="Invoice template"
                value="standard-v1"
                onChange={() => {}}
                data={[
                  { value: "standard-v1", label: "Standard" },
                ]}
              />
            </div>
          </section>

          <div className="actions">
            <Button variant="filled" type="submit" className="primary" loading={busy}>
              {busy ? "Saving…" : "Save settings"}
            </Button>
            <span role="status">{message}</span>
          </div>
        </form>
      )}
    </>
  );
}
