import { Button } from "@mantine/core";
import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { Invoice } from "./contracts";
import type { FinalizationCommand } from "./invoice-recovery";
import { Confirm, ErrorNotice } from "./ui";

export function FinalizationRecovery({ command, issued, resume }: {
  command: FinalizationCommand;
  issued: (invoice: Invoice) => void;
  resume: (error: ApiError) => void;
}) {
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<"checking" | "unknown" | "unconfirmed">("checking");
  const [error, setError] = useState<unknown>();
  const [confirm, setConfirm] = useState(false);
  const [invoice, setInvoice] = useState<Invoice>();

  useEffect(() => {
    let active = true;
    api.finalization(command).then((result) => {
      if (!active) return;
      if (result) setInvoice(result.invoice);
      else setStatus("unconfirmed");
    }).catch((e) => {
      if (!active) return;
      setError(e);
      setStatus("unknown");
    });
    return () => { active = false; };
  }, [command, attempt]);

  if (invoice) return (
    <div className="empty">
      <h2>Invoice {invoice.invoice_number_display} was issued</h2>
      <Button onClick={() => issued(invoice)}>Open invoice</Button>
    </div>
  );
  if (status === "checking") return <p className="loading" role="status">Checking finalization…</p>;

  return (
    <div className="empty">
      <h2>{status === "unconfirmed" ? "No invoice confirmed yet" : "Could not check finalization"}</h2>
      {status === "unconfirmed" && <p>Check again, or retry the original request to finish issuing this invoice.</p>}
      <ErrorNotice error={error} />
      <div className="actions">
        <Button variant={status === "unknown" ? "filled" : "default"} onClick={() => {
          setError(null);
          setStatus("checking");
          setAttempt((value) => value + 1);
        }}>Check again</Button>
        {status === "unconfirmed" && <Button onClick={() => setConfirm(true)}>Retry finalization</Button>}
        <a href="#/invoices">Return to invoices</a>
      </div>
      {confirm && <Confirm title="Retry finalization?" label="Retry original request"
        close={() => setConfirm(false)} action={async () => {
          try {
            setInvoice((await api.finalize(command.draftId, command.revision, command.key)).invoice);
          } catch (e) {
            if (e instanceof ApiError && ["FINALIZATION_BLOCKED", "STALE_DRAFT_REVISION"].includes(e.code)) {
              resume(e);
              return;
            }
            throw e;
          }
        }}>
        <p>If the original request already issued an invoice, you’ll get that invoice back. Otherwise, this can issue it now.</p>
      </Confirm>}
    </div>
  );
}
