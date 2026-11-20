import type {
  Draft,
  DraftInput,
  Invoice,
  InvoicePage,
  Client,
  ClientPage,
  ClientInput,
  IssuerProfile,
  IssuerInput,
  TaxProfile,
  TaxProfileInput,
  Settings,
  SettingsPatch,
  Account,
  MoneySummary,
  ClientSummary,
  DraftPage,
  IndianState,
  FinalizeResponse,
} from "./contracts";
import type { FinalizationCommand } from "./invoice-recovery";
import { privateCache } from "./private-cache";
import { sessionFetch } from "./session";

const base = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
export class ApiError extends Error {
  code: string;
  fields: Array<{ path: string; message: string }>;
  status: number;
  constructor(
    message: string,
    code = "CONNECTION_ERROR",
    fields: Array<{ path: string; message: string }> = [],
    status = 0,
  ) {
    super(message);
    this.code = code;
    this.fields = fields;
    this.status = status;
  }
}
async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
  key?: string,
): Promise<T> {
  if (method === "GET") return privateCache.load(path, () => fetchRequest<T>(path));
  const session = privateCache.sessionVersion;
  privateCache.invalidate();
  try {
    return await fetchRequest<T>(path, method, body, key);
  } finally {
    if (session === privateCache.sessionVersion) privateCache.invalidate();
  }
}
async function fetchRequest<T>(path: string, method = "GET", body?: unknown, key?: string): Promise<T> {
  let response: Response;
  try {
    response = await sessionFetch(`${base}/api/v1${path}`, {
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(key ? { "Idempotency-Key": key } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    throw new ApiError(
      "Cannot reach the invoice API. Check the connection and try again.",
    );
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new ApiError(
      error?.message ?? `API request failed (${response.status}).`,
      error?.code,
      error?.errors,
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  try {
    return await response.json();
  } catch {
    throw new ApiError("The API response could not be read. Check the connection and try again.");
  }
}
export function query(values: Record<string, string | number | undefined>) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== "") params.set(key, String(value));
  });
  return `?${params}`;
}
export const api = {
  indiaLocations: () => request<IndianState[]>("/locations/india"),
  me: (fresh = false) => fresh
    ? privateCache.load("/me", () => fetchRequest<Account>("/me"), false)
    : request<Account>("/me"),
  account: (display_name: string) =>
    request<Account>("/me", "PATCH", { display_name }),
  clients: (q = "") => request<ClientPage>(`/clients${q}`),
  client: (id: string) => request<Client>(`/clients/${id}`),
  clientSummary: () => request<ClientSummary>("/clients/summary"),
  saveClient: (body: ClientInput, id?: string) =>
    request<Client>(
      `/clients${id ? `/${id}` : ""}`,
      id ? "PATCH" : "POST",
      body,
    ),
  clientState: (id: string, action: "archive" | "restore") =>
    request<Client>(`/clients/${id}/${action}`, "POST"),
  deleteClient: (id: string) => request<void>(`/clients/${id}`, "DELETE"),
  invoices: (q = "", client?: string) =>
    request<InvoicePage>(
      client ? `/clients/${client}/invoices${q}` : `/invoices${q}`,
    ),
  invoice: (id: string) => request<Invoice>(`/invoices/${id}`),
  summary: (q = "", invoices = false) =>
    request<MoneySummary>(
      `/${invoices ? "invoices" : "dashboard"}/summary${q}`,
    ),
  drafts: (page = 1) => request<DraftPage>(`/drafts?page=${page}`),
  draft: (id: string, fresh = false) => fresh
    ? privateCache.load(`/drafts/${id}`, () => fetchRequest<Draft>(`/drafts/${id}`), false)
    : request<Draft>(`/drafts/${id}`),
  createDraft: (body: DraftInput = {}) =>
    request<Draft>("/drafts", "POST", body),
  saveDraft: (id: string, revision: number, body: DraftInput) =>
    request<Draft>(`/drafts/${id}`, "PATCH", {
      ...body,
      expected_revision: revision,
    }),
  deleteDraft: (id: string) => request<void>(`/drafts/${id}`, "DELETE"),
  finalize: (id: string, revision: number, key: string) =>
    request<FinalizeResponse>(
      `/drafts/${id}/finalize`,
      "POST",
      { expected_revision: revision },
      key,
    ),
  finalization: ({ draftId, revision, key }: FinalizationCommand) =>
    fetchRequest<FinalizeResponse | null>(
      `/drafts/${draftId}/finalization${query({ expected_revision: revision })}`,
      "GET", undefined, key,
    ),
  copy: (id: string, key: string) =>
    request<{ draft_id: string }>(
      `/invoices/${id}/create-draft`,
      "POST",
      undefined,
      key,
    ),
  payment: (id: string, paid?: string) =>
    request(
      `/invoices/${id}/mark-${paid ? "paid" : "unpaid"}`,
      "POST",
      paid ? { paid_date: paid } : undefined,
    ),
  issuer: () => request<IssuerProfile>("/issuer-profile"),
  saveIssuer: (body: IssuerInput) =>
    request<IssuerProfile>("/issuer-profile", "PUT", body),
  tax: (fresh = false) => fresh
    ? privateCache.load("/tax-profile", () => fetchRequest<TaxProfile>("/tax-profile"), false)
    : request<TaxProfile>("/tax-profile"),
  saveTax: (body: TaxProfileInput) =>
    request<TaxProfile>("/tax-profile", "PUT", body),
  settings: () => request<Settings>("/settings"),
  saveSettings: (body: SettingsPatch) =>
    request<Settings>("/settings", "PATCH", body),
};
export async function asset(file: File, purpose: string): Promise<string> {
  privateCache.invalidate();
  const response = await sessionFetch(`${base}/api/v1/assets?purpose=${purpose}`, {
    method: "POST",
    headers: { "Content-Type": file.type },
    body: file,
    signal: AbortSignal.timeout(15000),
  });
  if (!response.ok) {
    const e = await response.json();
    throw new ApiError(e.message, e.code, e.errors);
  }
  return (await response.json()).id;
}
export const assetUrl = (id: string) => `${base}/api/v1/assets/${id}`;
export async function removeAsset(id: string) {
  await request(`/assets/${id}`, "DELETE");
}
export async function exportPdf(
  invoice: Invoice,
  action: "download" | "share" | "print",
) {
  const response = await sessionFetch(`${base}/api/v1/invoices/${invoice.id}/pdf`, {
    signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) {
    const e = await response.json().catch(() => null);
    throw new Error(
      e?.message ?? "PDF export failed. Try again; your invoice is unchanged.",
    );
  }
  const blob = await response.blob();
  const file = new File(
    [blob],
    `invoice-${invoice.invoice_number_display}.pdf`,
    { type: "application/pdf" },
  );
  if (action === "share") {
    if (!navigator.canShare?.({ files: [file] }))
      throw new Error(
        "File sharing is unavailable in this browser. Use Download PDF instead.",
      );
    await navigator.share({
      files: [file],
      title: `Invoice ${invoice.invoice_number_display}`,
    });
    return;
  }
  const url = URL.createObjectURL(blob);
  if (action === "print") {
    const win = window.open(url);
    if (!win) {
      URL.revokeObjectURL(url);
      throw new Error("Allow popups to open the PDF for printing.");
    }
    win.addEventListener("load", () => win.print());
  } else {
    const link = document.createElement("a");
    link.href = url;
    link.download = file.name;
    link.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
