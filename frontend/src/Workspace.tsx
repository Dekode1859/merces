import { ActionIcon, Button, Drawer, Select, Tabs, UnstyledButton } from "@mantine/core";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import type {
  Client,
  Draft,
  Invoice,
  InvoicePage,
  DraftPage,
  MoneySummary,
} from "./contracts";
import { api, exportPdf, query, assetUrl } from "./api";
import { Confirm, Empty, ErrorNotice, Field, Scope } from "./ui";
import { useFormats } from "./format";

function useRemote<T>(load: () => Promise<T>, key: string) {
  const [attempt, setAttempt] = useState(0);
  const requestKey = JSON.stringify([key, attempt]);
  const [result, setResult] = useState<{
    requestKey: string;
    data?: T;
    error?: unknown;
  }>();
  const loader = useEffectEvent(load);
  useEffect(() => {
    let active = true;
    Promise.resolve()
      .then(() => loader())
      .then((data) => {
        if (active) setResult({ requestKey, data });
      })
      .catch((error) => {
        if (active) setResult({ requestKey, error });
      });
    return () => {
      active = false;
    };
  }, [requestKey]);
  // A different tab/filter must never render the previous request's data shape.
  const current = result?.requestKey === requestKey ? result : undefined;
  return {
    data: current?.data,
    error: current?.error,
    loading: !current,
    retry: () => setAttempt((value) => value + 1),
  };
}

function Loading() {
  return (
    <p className="loading" role="status">
      Loading…
    </p>
  );
}
function Pager({
  page,
  total,
  size = 25,
  change,
}: {
  page: number;
  total: number;
  size?: number;
  change: (p: number) => void;
}) {
  return (
    <div className="pagination">
      <span>
        {total
          ? `${(page - 1) * size + 1}–${Math.min(page * size, total)} of ${total}`
          : "0 records"}
      </span>
      <div className="actions">
        <ActionIcon variant="default"
          aria-label="Previous page"
          disabled={page === 1}
          onClick={() => change(page - 1)}
        >
          ←
        </ActionIcon>
        <ActionIcon variant="default"
          aria-label="Next page"
          disabled={page * size >= total}
          onClick={() => change(page + 1)}
        >
          →
        </ActionIcon>
      </div>
    </div>
  );
}
export function InvoiceTable({
  items,
  open,
  pay,
}: {
  items: Invoice[];
  open: (i: Invoice) => void;
  pay: (i: Invoice) => void;
}) {
  const { dateText, money } = useFormats();

  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>Invoice</th>
            <th>Client</th>
            <th>Issue date</th>
            <th>Due date</th>
            <th className="numeric">Amount</th>
            <th>Status</th>
            <th>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.id}>
              <td>
                <UnstyledButton className="table-link" onClick={() => open(i)}>
                  {i.invoice_number_display}
                </UnstyledButton>
                <small className="cell-sub">FY {i.financial_year}</small>
              </td>
              <td>
                <UnstyledButton className="table-link plain" onClick={() => open(i)}>
                  {i.client_snapshot.name}
                </UnstyledButton>
              </td>
              <td>{dateText(i.issue_date)}</td>
              <td>{dateText(i.due_date)}</td>
              <td className="numeric amount">
                {money(i.grand_total)}
              </td>
              <td>
                <span className={`status ${i.payment_status}`}>
                  <span aria-hidden="true">●</span>{" "}
                  {i.payment_status === "paid" ? "Paid" : "Unpaid"}
                </span>
              </td>
              <td>
                <Button variant="subtle" className="text-button" onClick={() => pay(i)}>
                  {i.payment_status === "paid" ? "Mark unpaid" : "Mark paid"}
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function Metrics({ summary }: { summary: MoneySummary }) {
  const { money } = useFormats();
  return (
    <div className="metrics">
      <div className="metric">
        <span>Amount paid</span>
        <strong>{money(summary.paid_amount ?? "0")}</strong>
        <small>Recorded payments</small>
      </div>
      <div className="metric">
        <span>Amount unpaid</span>
        <strong>{money(summary.unpaid_amount ?? "0")}</strong>
        <small>Awaiting payment</small>
      </div>
      <div className="metric">
        <span>Clients served</span>
        <strong>{summary.clients_served}</strong>
        <small>In this period</small>
      </div>
      <div className="metric">
        <span>Services billed</span>
        <strong>{summary.services_billed}</strong>
        <small>{summary.invoice_count} issued invoices</small>
      </div>
    </div>
  );
}
export function InvoiceList({
  home = false,
  epoch,
  open,
  pay,
  resume,
  create,
  name,
}: {
  home?: boolean;
  epoch: number;
  open: (i: Invoice) => void;
  pay: (i: Invoice) => void;
  resume: (d: Draft) => void;
  create: () => void;
  name: string;
}) {
  const { scopeQuery, money, dateText } = useFormats();

  const [kpiScope, setKpiScope] = useState("month"),
    [listScope, setListScope] = useState(home ? "month" : "all"),
    [tab, setTab] = useState("generated"),
    [search, setSearch] = useState(""),
    [payment, setPayment] = useState(""),
    [sort, setSort] = useState("-issue_date"),
    [page, setPage] = useState(1);
  const sq = query(scopeQuery(kpiScope)),
    lq = query({
      ...scopeQuery(listScope),
      search,
      payment_status: payment,
      sort,
      page,
    });
  const summary = useRemote(
    () => api.summary(sq, !home),
    `${sq}:${epoch}:${home}`,
  );
  const list = useRemote<InvoicePage | DraftPage>(
    () => (tab === "drafts" ? api.drafts(page) : api.invoices(lq)),
    `${tab}:${lq}:${page}:${epoch}`,
  );
  const change = (f: (v: string) => void) => (v: string) => {
    f(v);
    setPage(1);
  };
  return (
    <>
      <header className="page-header">
        <div>
          <h1>{home ? `Hello${name ? `, ${name}` : ""}.` : "Invoices"}</h1>
          <p className="muted">
            {home
              ? "A clear view of your billable work."
              : "Your issued invoices and work in progress."}
          </p>
        </div>
        <Scope value={kpiScope} change={setKpiScope} label="KPI date range" />
      </header>
      <ErrorNotice error={summary.error} retry={summary.retry} />
      {summary.loading ? (
        <Loading />
      ) : (
        summary.data && <Metrics summary={summary.data} />
      )}
      <section className="activity">
        <div className="section-heading">
          <h2>{home ? "Recent activity" : "Invoice history"}</h2>
          <Button variant="filled" className="primary" onClick={create}>
            + New invoice
          </Button>
        </div>
        <Tabs value={tab} onChange={(value) => {
          if (value === "generated" || value === "drafts") { setTab(value); setPage(1); }
        }}>
          <Tabs.List aria-label="Invoice state">
            <Tabs.Tab value="generated">Generated</Tabs.Tab>
            <Tabs.Tab value="drafts">Drafts</Tabs.Tab>
          </Tabs.List>
          <Tabs.Panel value={tab}>
        {tab === "generated" && (
          <div className="list-controls">
            <Field
              label="Search invoices"
              className="search-input"
              placeholder="Search client or invoice…"
              value={search}
              maxLength={200}
              onChange={(e) => change(setSearch)(e.target.value)}
            />
            <Scope
              value={listScope}
              change={change(setListScope)}
              label="Invoice list date range"
            />
            <Select
              aria-label="Payment status"
              value={payment}
              onChange={(next) => change(setPayment)(next ?? "")}
              data={[
                { value: "", label: "All payment states" },
                { value: "unpaid", label: "Unpaid" },
                { value: "paid", label: "Paid" },
              ]}
            />
            <Select
              aria-label="Sort invoices"
              value={sort}
              onChange={(next) => change(setSort)(next ?? "")}
              data={[
                { value: "-issue_date", label: "Newest first" },
                { value: "issue_date", label: "Oldest first" },
                { value: "-amount", label: "Highest amount" },
                { value: "invoice_number", label: "Invoice number" },
              ]}
            />
          </div>
        )}
        <ErrorNotice error={list.error} retry={list.retry} />
        {list.loading ? (
          <Loading />
        ) : list.data?.items.length ? (
          tab === "drafts" ? (
            <div className="draft-list">
              {(list.data.items as Draft[]).map((d) => (
                <UnstyledButton key={d.id} onClick={() => resume(d)}>
                  <div>
                    <strong>
                      {d.resolved_client?.display_name || "Untitled draft"}
                    </strong>
                    <small>
                      Last saved {dateText(d.updated_at)} ·{" "}
                      {d.line_items.length} services
                    </small>
                  </div>
                  <div>
                    <strong>{money(d.grand_total)}</strong>
                    <span>Resume →</span>
                  </div>
                </UnstyledButton>
              ))}
            </div>
          ) : (
            <InvoiceTable
              items={list.data.items as Invoice[]}
              open={open}
              pay={pay}
            />
          )
        ) : (
          !list.error && (
            <Empty
              title={
                tab === "drafts"
                  ? "No unfinished drafts"
                  : "No invoices in this view"
              }
            >
              <p>
                {tab === "drafts"
                  ? "Start an invoice and come back to it whenever you need."
                  : "Create an invoice or change your filters to see more activity."}
              </p>
              <Button onClick={create}>Create invoice</Button>
            </Empty>
          )
        )}
        {list.data && (
          <Pager page={page} total={list.data.total} change={setPage} />
        )}
          </Tabs.Panel>
        </Tabs>
      </section>
    </>
  );
}
export function Clients({
  epoch,
  createInvoice,
  newClient,
  openClient,
}: {
  epoch: number;
  createInvoice: (id: string) => void;
  newClient: () => void;
  openClient: (id: string) => void;
}) {
  const { money, dateText } = useFormats();
  const [status, setStatus] = useState("active"),
    [search, setSearch] = useState(""),
    [sort, setSort] = useState("display_name"),
    [page, setPage] = useState(1),
    [restore, setRestore] = useState<Client | null>(null),
    [refresh, setRefresh] = useState(0);
  const q = query({ status, search, sort, page }),
    list = useRemote(() => api.clients(q), `${q}:${epoch}:${refresh}`),
    stats = useRemote(() => api.clientSummary(), `${epoch}:${refresh}`);
  return (
    <>
      <header className="page-header">
        <div>
          <h1>Clients</h1>
          <p className="muted">The people and businesses you work with.</p>
        </div>
        <Button variant="filled" className="primary" onClick={newClient}>
          + New client
        </Button>
      </header>
      <ErrorNotice error={stats.error} retry={stats.retry} />
      {stats.data && (
        <div className="metrics client-metrics">
          {[
            ["Active clients", stats.data.active_clients],
            ["Clients served", stats.data.served_clients],
            ["Archived clients", stats.data.archived_clients],
          ].map(([label, v]) => (
            <div className="metric" key={label}>
              <span>{label}</span>
              <strong>{v}</strong>
            </div>
          ))}
        </div>
      )}
      <Tabs value={status} onChange={(value) => {
        if (value === "active" || value === "archived") { setStatus(value); setPage(1); }
      }}>
        <Tabs.List aria-label="Client state">
          <Tabs.Tab value="active">Active</Tabs.Tab>
          <Tabs.Tab value="archived">Archived</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value={status}>

      <div className="list-controls">
        <Field
          label="Search clients"
          placeholder="Search clients…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
        />
        <Select
          aria-label="Sort clients"
          value={sort}
          onChange={(next) => {
            setSort(next ?? "");
            setPage(1);
          }}
          data={[
            { value: "display_name", label: "Name A–Z" },
            { value: "-display_name", label: "Name Z–A" },
            { value: "-created_at", label: "Newest first" },
          ]}
        />
      </div>
      <ErrorNotice error={list.error} retry={list.retry} />
      {list.loading ? (
        <Loading />
      ) : list.data?.items.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Client</th>
                <th>Contact</th>
                <th>Invoices</th>
                <th>Unpaid</th>
                <th>Last billed</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((c) => (
                <tr key={c.id}>
                  <td>
                    <UnstyledButton
                      className="table-link"
                      onClick={() => openClient(c.id)}
                    >
                      {c.display_name}
                    </UnstyledButton>
                    <small className="cell-sub">
                      {c.entity_type === "organization"
                        ? "Organization"
                        : "Individual"}
                    </small>
                  </td>
                  <td>{c.contact?.email || c.contact?.phone || "—"}</td>
                  <td>{c.metrics?.invoice_count ?? 0}</td>
                  <td>
                    {money(c.metrics?.unpaid_amount ?? "0")}
                  </td>
                  <td>{dateText(c.metrics?.last_invoice_date)}</td>
                  <td>
                    <Button variant="subtle"
                      className="text-button"
                      onClick={() =>
                        status === "active"
                          ? createInvoice(c.id)
                          : setRestore(c)
                      }
                    >
                      {status === "active" ? "Create invoice" : "Restore"}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        !list.error && (
          <Empty
            title={
              status === "active"
                ? "Your next client starts here"
                : "No archived clients"
            }
          >
            <p>
              {status === "active"
                ? "Save their details once. Reuse them on every invoice."
                : "Archived clients keep their complete invoice history."}
            </p>
            {status === "active" && (
              <Button onClick={newClient}>Add a client</Button>
            )}
          </Empty>
        )
      )}
      {list.data && (
        <Pager page={page} total={list.data.total} change={setPage} />
      )}
        </Tabs.Panel>
      </Tabs>
      {restore && (
        <Confirm
          title="Restore this client?"
          close={() => setRestore(null)}
          label="Restore client"
          action={async () => {
            await api.clientState(restore.id, "restore");
            setRefresh((v) => v + 1);
          }}
        >
          <p>
            {restore.display_name} will become active and available for new
            invoices.
          </p>
        </Confirm>
      )}
    </>
  );
}
export function ClientDetail({
  id,
  epoch,
  back,
  edit,
  create,
  open,
  pay,
  changed,
}: {
  id: string;
  epoch: number;
  back: () => void;
  edit: (c: Client) => void;
  create: (id: string) => void;
  open: (i: Invoice) => void;
  pay: (i: Invoice) => void;
  changed: () => void;
}) {
  const { money, dateText, scopeQuery } = useFormats();
  const [page, setPage] = useState(1),
    [payment, setPayment] = useState(""),
    [scope, setScope] = useState("all"),
    [action, setAction] = useState("");
  const client = useRemote(() => api.client(id), `${id}:${epoch}`),
    q = query({ ...scopeQuery(scope), payment_status: payment, page }),
    invoices = useRemote(() => api.invoices(q, id), `${id}:${q}:${epoch}`),
    c = client.data;
  return (
    <>
      <Button variant="subtle" className="text-button" onClick={back}>
        ← Clients
      </Button>
      <ErrorNotice error={client.error} retry={client.retry} />
      {client.loading && <Loading />}
      {c && (
        <>
          <header className="page-header">
            <div>
              <h1>{c.display_name}</h1>
              <span className={`status ${c.status}`}>{c.status}</span>
            </div>
            <div className="actions">
              <Button onClick={() => edit(c)}>Edit client</Button>
              {c.status === "active" ? (
                <Button variant="filled" className="primary" onClick={() => create(c.id)}>
                  + Create invoice
                </Button>
              ) : (
                <Button onClick={() => setAction("restore")}>
                  Restore client
                </Button>
              )}
            </div>
          </header>
          <section className="client-information">
            <div>
              <h3>Billing details</h3>
              <strong>{c.legal_name || c.display_name}</strong>
              <p>
                {c.billing_address?.line1}
                <br />
                {c.billing_address?.city} {c.billing_address?.state}{" "}
                {c.billing_address?.postal_code}
                <br />
                {c.billing_address?.country}
              </p>
            </div>
            <div>
              <h3>Contact & tax</h3>
              <p>
                {c.contact?.email || "No email"}
                <br />
                {c.contact?.phone || "No phone"}
              </p>
              <p>
                GSTIN: {c.tax_info?.gstin || "—"}
                <br />
                PAN: {c.tax_info?.pan || "—"}
              </p>
            </div>
            <div>
              <h3>Relationship</h3>
              <p>
                {c.metrics?.invoice_count ?? 0} invoices
                <br />
                Last billed {dateText(c.metrics?.last_invoice_date)}
              </p>
              <p>
                <strong>{money(c.metrics?.billed_amount ?? "0")} billed</strong><br />
                {money(c.metrics?.paid_amount ?? "0")} paid<br />
                {money(c.metrics?.unpaid_amount ?? "0")} unpaid
              </p>
            </div>
          </section>
          <div className="section-heading">
            <h2>Invoice history</h2>
            <div className="actions">
              <Scope
                value={scope}
                change={(v) => {
                  setScope(v);
                  setPage(1);
                }}
                label="Client invoice date range"
              />
              <Select
                aria-label="Client payment status"
                value={payment}
                onChange={(next) => {
                  setPayment(next ?? "");
                  setPage(1);
                }}
                data={[
                  { value: "", label: "All payment states" },
                  { value: "paid", label: "Paid" },
                  { value: "unpaid", label: "Unpaid" },
                ]}
              />
            </div>
          </div>
          <ErrorNotice error={invoices.error} retry={invoices.retry} />
          {invoices.loading ? (
            <Loading />
          ) : invoices.data?.items.length ? (
            <InvoiceTable items={invoices.data.items} open={open} pay={pay} />
          ) : (
            !invoices.error && <Empty title="No invoices in this view" />
          )}
          {invoices.data && (
            <Pager page={page} total={invoices.data.total} change={setPage} />
          )}
          <div className="client-management">
            <Button
              onClick={() =>
                setAction(c.status === "active" ? "archive" : "restore")
              }
            >
              {c.status === "active" ? "Archive client" : "Restore client"}
            </Button>
            {!c.metrics?.invoice_count && (
              <Button color="red" variant="outline"
                className="destructive"
                onClick={() => setAction("delete")}
              >
                Delete unused client
              </Button>
            )}
          </div>
          {action && (
            <Confirm
              title={`${action === "delete" ? "Delete" : action === "archive" ? "Archive" : "Restore"} this client?`}
              label={`${action === "delete" ? "Delete" : action === "archive" ? "Archive" : "Restore"} client`}
              destructive={action === "delete"}
              close={() => setAction("")}
              action={async () => {
                if (action === "delete") {
                  await api.deleteClient(id);
                  back();
                } else
                  await api.clientState(id, action as "archive" | "restore");
                changed();
              }}
            >
              <p>
                {action === "delete"
                  ? "This permanently deletes the unused client."
                  : action === "archive"
                    ? "The client will be hidden from new invoice selection. Invoice history remains unchanged."
                    : "The client will become available for new invoices."}
              </p>
            </Confirm>
          )}
        </>
      )}
    </>
  );
}
function SnapshotParty({ party }: { party: Invoice["client_snapshot"] }) {
  const address = party.address;
  const lines = [
    party.legal_name, address.line1, address.line2,
    [address.city, address.state, address.postal_code].filter(Boolean).join(", "),
    address.country, party.contact.email, party.contact.phone,
  ];
  return <>
    <h3>{party.name}</h3>
    <p>{lines.filter(Boolean).map((line, index) => <span className="party-line" key={index}>{line}</span>)}</p>
    {(["pan", "gstin"] as const).map((key) => party.tax_identifiers[key]
      ? <p key={key}>{key.toUpperCase()} {party.tax_identifiers[key]}</p> : null)}
  </>;
}

export function InvoiceDocument({ invoice: i }: { invoice: Invoice }) {
  const { dateText, money } = useFormats();
  return (
    <article className="invoice-document">
      <div className="invoice-document-head">
        <div>
          {i.issuer_snapshot.branding?.logo_asset_id ? (
            <img
              className="invoice-logo"
              src={assetUrl(i.issuer_snapshot.branding.logo_asset_id)}
              alt="Issuer logo"
            />
          ) : (
            <span className="brand-mark" aria-hidden="true">
              m.
            </span>
          )}
          <SnapshotParty party={i.issuer_snapshot} />
        </div>
        <div>
          <h2>Invoice</h2>
          <strong>{i.invoice_number_display}</strong>
          <p>FY {i.financial_year}</p>
        </div>
      </div>
      <div className="invoice-parties">
        <div>
          <small>BILL TO</small>
          <SnapshotParty party={i.client_snapshot} />
        </div>
        <dl>
          <div>
            <dt>Issued</dt>
            <dd>{dateText(i.issue_date)}</dd>
          </div>
          <div>
            <dt>Due</dt>
            <dd>{dateText(i.due_date)}</dd>
          </div>
        </dl>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Description</th>
              <th>Qty / hours</th>
              <th className="numeric">Rate</th>
              <th className="numeric">Amount</th>
            </tr>
          </thead>
          <tbody>
            {i.line_items.map((l) => (
              <tr key={l.id}>
                <td>
                  {l.description}
                  {l.sac_code && (
                    <small className="cell-sub">SAC {l.sac_code}</small>
                  )}
                </td>
                <td>
                  {l.quantity_value} {l.billing_mode === "hours" ? "hrs" : ""}
                </td>
                <td className="numeric">
                  {money(l.unit_rate ?? "0")}
                </td>
                <td className="numeric">{money(l.line_total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="invoice-totals">
        <div>
          <dt>Subtotal</dt>
          <dd>{money(i.subtotal)}</dd>
        </div>
        {i.tax.enabled && (
          <>
            <div>
              <dt>
                GST {i.tax.rate}%{" "}
                {i.tax.reverse_charge ? "· reverse charge" : ""}
              </dt>
              <dd>{money(i.tax_total)}</dd>
            </div>
            {Object.entries(i.tax_components)
              .filter(([, v]) => Number(v) > 0)
              .map(([k, v]) => (
                <div key={k}>
                  <dt>{k.toUpperCase()}</dt>
                  <dd>{money(v)}</dd>
                </div>
              ))}
            <p>Place of supply: {i.tax.place_of_supply}</p>
          </>
        )}
        <div className="total">
          <dt>Amount due</dt>
          <dd>{money(i.grand_total)}</dd>
        </div>
      </dl>
      {i.notes && (
        <section className="invoice-note">
          <h4>Notes</h4>
          <p>{i.notes}</p>
        </section>
      )}
      <section className="invoice-note">
        <h4>Payment details</h4>
        {Object.entries(i.issuer_snapshot.payment_details)
          .filter(([, v]) => v)
          .map(([k, v]) => (
            <p key={k}>
              <span>{k.replaceAll("_", " ")}:</span> {v}
            </p>
          ))}
      </section>
      {i.issuer_snapshot.branding?.signature_asset_id && (
        <img
          className="signature"
          alt="Issuer signature"
          src={assetUrl(i.issuer_snapshot.branding.signature_asset_id)}
        />
      )}
    </article>
  );
}
export function Preview({
  invoice,
  close,
  pay,
  copy,
}: {
  invoice: Invoice;
  close: () => void;
  pay: (i: Invoice) => void;
  copy: (i: Invoice, key: string) => Promise<void>;
}) {
  const [error, setError] = useState<unknown>(),
    [busy, setBusy] = useState(false),
    key = useRef(crypto.randomUUID());
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer
      opened
      position="right"
      onClose={close}
      size="var(--invoice-preview-width)"
      classNames={{ content: "modal invoice-preview", body: "invoice-preview-content", header: "modal-header", title: "modal-title" }}
      closeButtonProps={{ "aria-label": "Close invoice preview" }}
      title={`Invoice ${invoice.invoice_number_display}`}
    >
      <div className="preview-toolbar">
        <div className="actions">
          <Button variant="filled"
            disabled={busy}
            className="primary"
            onClick={() => void run(() => exportPdf(invoice, "download"))}
          >
            Download PDF
          </Button>
          <Button
            disabled={busy}
            onClick={() => void run(() => exportPdf(invoice, "share"))}
          >
            Share
          </Button>
          <Button
            disabled={busy}
            onClick={() => void run(() => exportPdf(invoice, "print"))}
          >
            Print
          </Button>
        </div>
        <span className={`status ${invoice.payment_status}`}>
          {invoice.payment_status === "paid" ? "Paid" : "Unpaid"}
        </span>
      </div>
      <div className="preview-body">
        <ErrorNotice error={error} />
        <InvoiceDocument invoice={invoice} />
      </div>
      <footer>
        <Button
          disabled={busy}
          onClick={() => void run(() => copy(invoice, key.current))}
        >
          Create new from this
        </Button>
        <Button disabled={busy} onClick={() => pay(invoice)}>
          {invoice.payment_status === "paid" ? "Mark unpaid" : "Mark paid"}
        </Button>
      </footer>
    </Drawer>
  );
}
export function Payment({
  invoice,
  close,
  changed,
}: {
  invoice: Invoice;
  close: () => void;
  changed: () => Promise<void>;
}) {
  const { money, today } = useFormats();
  const [date, setDate] = useState(today());
  return (
    <Confirm
      title={
        invoice.payment_status === "paid"
          ? "Mark invoice unpaid?"
          : "Record a payment"
      }
      label={
        invoice.payment_status === "paid" ? "Mark unpaid" : "Confirm payment"
      }
      close={close}
      action={async () => {
        await api.payment(
          invoice.id,
          invoice.payment_status === "paid" ? undefined : date,
        );
        await changed();
      }}
    >
      {invoice.payment_status === "paid" ? (
        <p>
          The recorded payment date will be cleared. The issued invoice content
          stays unchanged.
        </p>
      ) : (
        <>
          <p>
            Invoice {invoice.invoice_number_display} ·{" "}
            {money(invoice.grand_total)}
          </p>
          <Field
            label="Payment date"
            type="date"
            value={date}
            onChange={(e) => setDate(e.target.value)}
            required
          />
          <p className="muted">This records your confirmation of payment.</p>
        </>
      )}
    </Confirm>
  );
}
