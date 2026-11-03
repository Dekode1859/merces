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
import { Confirm, Empty, ErrorNotice, Field, Modal, Scope } from "./ui";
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
        <button
          aria-label="Previous page"
          disabled={page === 1}
          onClick={() => change(page - 1)}
        >
          ←
        </button>
        <button
          aria-label="Next page"
          disabled={page * size >= total}
          onClick={() => change(page + 1)}
        >
          →
        </button>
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
                <button className="table-link" onClick={() => open(i)}>
                  {i.invoice_number_display}
                </button>
                <small className="cell-sub">FY {i.financial_year}</small>
              </td>
              <td>
                <button className="table-link plain" onClick={() => open(i)}>
                  {i.client_snapshot.name}
                </button>
              </td>
              <td>{dateText(i.issue_date)}</td>
              <td>{dateText(i.due_date)}</td>
              <td className="numeric amount">
                {money(i.grand_total, i.currency)}
              </td>
              <td>
                <span className={`status ${i.payment_status}`}>
                  <span aria-hidden="true">●</span>{" "}
                  {i.payment_status === "paid" ? "Paid" : "Unpaid"}
                </span>
              </td>
              <td>
                <button className="text-button" onClick={() => pay(i)}>
                  {i.payment_status === "paid" ? "Mark unpaid" : "Mark paid"}
                </button>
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
        {summary.currencies.length ? (
          summary.currencies.map((b) => (
            <strong key={b.currency}>
              {money(b.paid_amount ?? "0", b.currency)}
            </strong>
          ))
        ) : (
          <strong>—</strong>
        )}
        <small>Recorded payments</small>
      </div>
      <div className="metric">
        <span>Amount unpaid</span>
        {summary.currencies.length ? (
          summary.currencies.map((b) => (
            <strong key={b.currency}>
              {money(b.unpaid_amount ?? "0", b.currency)}
            </strong>
          ))
        ) : (
          <strong>—</strong>
        )}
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
    [currency, setCurrency] = useState(""),
    [sort, setSort] = useState("-issue_date"),
    [page, setPage] = useState(1);
  const sq = query(scopeQuery(kpiScope)),
    lq = query({
      ...scopeQuery(listScope),
      search,
      payment_status: payment,
      currency,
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
          <button className="primary" onClick={create}>
            + New invoice
          </button>
        </div>
        <div className="tabs" role="tablist" aria-label="Invoice state">
          {["generated", "drafts"].map((v) => (
            <button
              role="tab"
              aria-selected={tab === v}
              className={tab === v ? "active" : ""}
              key={v}
              onClick={() => {
                setTab(v);
                setPage(1);
              }}
            >
              {v === "generated" ? "Generated" : "Drafts"}
            </button>
          ))}
        </div>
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
            <select
              aria-label="Payment status"
              value={payment}
              onChange={(e) => change(setPayment)(e.target.value)}
            >
              <option value="">All payment states</option>
              <option value="unpaid">Unpaid</option>
              <option value="paid">Paid</option>
            </select>
            <select
              aria-label="Invoice currency"
              value={currency}
              onChange={(e) => change(setCurrency)(e.target.value)}
            >
              <option value="">All currencies</option>
              {["INR", "USD", "EUR", "GBP", "AUD", "CAD", "SGD"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
            <select
              aria-label="Sort invoices"
              value={sort}
              onChange={(e) => change(setSort)(e.target.value)}
            >
              <option value="-issue_date">Newest first</option>
              <option value="issue_date">Oldest first</option>
              <option value="-amount">Highest amount</option>
              <option value="invoice_number">Invoice number</option>
            </select>
          </div>
        )}
        <ErrorNotice error={list.error} retry={list.retry} />
        {list.loading ? (
          <Loading />
        ) : list.data?.items.length ? (
          tab === "drafts" ? (
            <div className="draft-list">
              {(list.data.items as Draft[]).map((d) => (
                <button key={d.id} onClick={() => resume(d)}>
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
                    <strong>{money(d.grand_total, d.currency)}</strong>
                    <span>Resume →</span>
                  </div>
                </button>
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
              <button onClick={create}>Create invoice</button>
            </Empty>
          )
        )}
        {list.data && (
          <Pager page={page} total={list.data.total} change={setPage} />
        )}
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
        <button className="primary" onClick={newClient}>
          + New client
        </button>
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
      <div className="tabs" role="tablist" aria-label="Client state">
        {["active", "archived"].map((v) => (
          <button
            key={v}
            role="tab"
            aria-selected={status === v}
            className={status === v ? "active" : ""}
            onClick={() => {
              setStatus(v);
              setPage(1);
            }}
          >
            {v === "active" ? "Active" : "Archived"}
          </button>
        ))}
      </div>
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
        <select
          aria-label="Sort clients"
          value={sort}
          onChange={(e) => {
            setSort(e.target.value);
            setPage(1);
          }}
        >
          <option value="display_name">Name A–Z</option>
          <option value="-display_name">Name Z–A</option>
          <option value="-created_at">Newest first</option>
        </select>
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
                    <button
                      className="table-link"
                      onClick={() => openClient(c.id)}
                    >
                      {c.display_name}
                    </button>
                    <small className="cell-sub">
                      {c.entity_type === "organization"
                        ? "Organization"
                        : "Individual"}
                    </small>
                  </td>
                  <td>{c.contact?.email || c.contact?.phone || "—"}</td>
                  <td>{c.metrics?.invoice_count ?? 0}</td>
                  <td>
                    {c.metrics?.currencies?.length
                      ? c.metrics.currencies.map((b) => (
                          <div key={b.currency}>
                            {money(b.unpaid_amount ?? "0", b.currency)}
                          </div>
                        ))
                      : "—"}
                  </td>
                  <td>{dateText(c.metrics?.last_invoice_date)}</td>
                  <td>
                    <button
                      className="text-button"
                      onClick={() =>
                        status === "active"
                          ? createInvoice(c.id)
                          : setRestore(c)
                      }
                    >
                      {status === "active" ? "Create invoice" : "Restore"}
                    </button>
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
              <button onClick={newClient}>Add a client</button>
            )}
          </Empty>
        )
      )}
      {list.data && (
        <Pager page={page} total={list.data.total} change={setPage} />
      )}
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
      <button className="text-button" onClick={back}>
        ← Clients
      </button>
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
              <button onClick={() => edit(c)}>Edit client</button>
              {c.status === "active" ? (
                <button className="primary" onClick={() => create(c.id)}>
                  + Create invoice
                </button>
              ) : (
                <button onClick={() => setAction("restore")}>
                  Restore client
                </button>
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
              {c.metrics?.currencies?.map((b) => (
                <p key={b.currency}>
                  <strong>
                    {money(b.billed_amount ?? "0", b.currency)} billed
                  </strong>
                  <br />
                  {money(b.paid_amount ?? "0", b.currency)} paid
                  <br />
                  {money(b.unpaid_amount ?? "0", b.currency)} unpaid
                </p>
              ))}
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
              <select
                aria-label="Client payment status"
                value={payment}
                onChange={(e) => {
                  setPayment(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All payment states</option>
                <option value="paid">Paid</option>
                <option value="unpaid">Unpaid</option>
              </select>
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
            <button
              onClick={() =>
                setAction(c.status === "active" ? "archive" : "restore")
              }
            >
              {c.status === "active" ? "Archive client" : "Restore client"}
            </button>
            {!c.metrics?.invoice_count && (
              <button
                className="destructive"
                onClick={() => setAction("delete")}
              >
                Delete unused client
              </button>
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
          <h3>{i.issuer_snapshot.name}</h3>
          <p>
            {i.issuer_snapshot.address.line1}
            <br />
            {i.issuer_snapshot.address.city}, {i.issuer_snapshot.address.state}
            <br />
            {i.issuer_snapshot.contact.email}
          </p>
          {i.issuer_snapshot.tax_identifiers.gstin && (
            <p>GSTIN {i.issuer_snapshot.tax_identifiers.gstin}</p>
          )}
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
          <h3>{i.client_snapshot.name}</h3>
          <p>
            {i.client_snapshot.address.line1}
            <br />
            {i.client_snapshot.address.city}, {i.client_snapshot.address.state}
            <br />
            {i.client_snapshot.contact.email}
          </p>
          {i.client_snapshot.tax_identifiers.gstin && (
            <p>GSTIN {i.client_snapshot.tax_identifiers.gstin}</p>
          )}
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
                  {money(l.unit_rate ?? "0", i.currency)}
                </td>
                <td className="numeric">{money(l.line_total, i.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="invoice-totals">
        <div>
          <dt>Subtotal</dt>
          <dd>{money(i.subtotal, i.currency)}</dd>
        </div>
        {i.tax.enabled && (
          <>
            <div>
              <dt>
                GST {i.tax.rate}%{" "}
                {i.tax.reverse_charge ? "· reverse charge" : ""}
              </dt>
              <dd>{money(i.tax_total, i.currency)}</dd>
            </div>
            {Object.entries(i.tax_components)
              .filter(([, v]) => Number(v) > 0)
              .map(([k, v]) => (
                <div key={k}>
                  <dt>{k.toUpperCase()}</dt>
                  <dd>{money(v, i.currency)}</dd>
                </div>
              ))}
            <p>Place of supply: {i.tax.place_of_supply}</p>
          </>
        )}
        <div className="total">
          <dt>Amount due</dt>
          <dd>{money(i.grand_total, i.currency)}</dd>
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
    <Modal
      title={`Invoice ${invoice.invoice_number_display}`}
      close={close}
      wide
    >
      <div className="preview-toolbar">
        <div className="actions">
          <button
            disabled={busy}
            className="primary"
            onClick={() => void run(() => exportPdf(invoice, "download"))}
          >
            Download PDF
          </button>
          <button
            disabled={busy}
            onClick={() => void run(() => exportPdf(invoice, "share"))}
          >
            Share
          </button>
          <button
            disabled={busy}
            onClick={() => void run(() => exportPdf(invoice, "print"))}
          >
            Print
          </button>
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
        <button
          disabled={busy}
          onClick={() => void run(() => copy(invoice, key.current))}
        >
          Create new from this
        </button>
        <button disabled={busy} onClick={() => pay(invoice)}>
          {invoice.payment_status === "paid" ? "Mark unpaid" : "Mark paid"}
        </button>
      </footer>
    </Modal>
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
            {money(invoice.grand_total, invoice.currency)}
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
