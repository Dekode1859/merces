import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode, InputHTMLAttributes } from "react";
import { ApiError } from "./api";
export function Field({
  label,
  error,
  formatMessage,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string; formatMessage?: string }) {
  const generatedId = useId();
  const id = props.id ?? props.name ?? generatedId;
  const [nativeError, setNativeError] = useState("");
  const shownError = error || nativeError;
  const validationMessage = (input: HTMLInputElement) => input.validity.patternMismatch
    ? formatMessage || "Check the format of this value."
    : input.validationMessage;
  return (
    <label className="field" htmlFor={id}>
      <span id={`${id}-label`}>{label}</span>
      <input
        {...props}
        id={id}
        aria-labelledby={`${id}-label`}
        aria-invalid={!!shownError}
        aria-describedby={shownError ? `${id}-error` : undefined}
        onInvalid={(event) => {
          setNativeError(validationMessage(event.currentTarget));
          props.onInvalid?.(event);
        }}
        onBlur={(event) => {
          setNativeError(validationMessage(event.currentTarget));
          props.onBlur?.(event);
        }}
        onChange={(event) => {
          if (nativeError) setNativeError(validationMessage(event.currentTarget));
          props.onChange?.(event);
        }}
      />
      {shownError && (
        <small id={`${id}-error`} className="error-text">
          {shownError}
        </small>
      )}
    </label>
  );
}
export function ErrorNotice({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  if (!error) return null;
  return (
    <div className="notice error" role="alert">
      <strong>{error instanceof Error ? error.message : String(error)}</strong>
      {error instanceof ApiError && error.fields.length > 0 && (
        <ul>
          {error.fields.map((e, i) => (
            <li key={i}>
              {e.path}: {e.message}
            </li>
          ))}
        </ul>
      )}
      {retry && (
        <button className="text-button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-mark" aria-hidden="true">
        ≡
      </div>
      <h3>{title}</h3>
      {children}
    </div>
  );
}
export function Modal({
  title,
  close,
  children,
  wide = false,
  dismissible = true,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
  dismissible?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current!;
    const previous = document.activeElement as HTMLElement;
    dialog.showModal();
    return () => {
      dialog.close();
      previous?.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      className={wide ? "modal wide" : "modal"}
      onCancel={(e) => {
        e.preventDefault();
        if (dismissible) close();
      }}
      onClick={(e) => {
        if (dismissible && e.target === e.currentTarget) close();
      }}
    >
      <header>
        <h2 id={titleId}>{title}</h2>
        <button
          className="icon-button"
          disabled={!dismissible}
          aria-label="Close dialog"
          onClick={close}
        >
          ×
        </button>
      </header>
      {children}
    </dialog>
  );
}
export function Confirm({
  title,
  children,
  action,
  close,
  label = "Confirm",
  destructive = false,
  wide = false,
  dismissible = true,
}: {
  title: string;
  children: ReactNode;
  action: () => Promise<void>;
  close: () => void;
  label?: string;
  destructive?: boolean;
  wide?: boolean;
  dismissible?: boolean;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>();
  return (
    <Modal
      wide={wide}
      dismissible={dismissible && !busy}
      title={title}
      close={() => {
        if (!busy) close();
      }}
    >
      <div className="modal-body">
        {children}
        <ErrorNotice error={error} />
      </div>
      <footer>
        <button onClick={close} disabled={busy || !dismissible}>
          Cancel
        </button>
        <button
          className={destructive ? "danger" : "primary"}
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError(null);
            try {
              await action();
              close();
            } catch (e) {
              setError(e);
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? "Working…" : label}
        </button>
      </footer>
    </Modal>
  );
}
export function Scope({
  value,
  change,
  label = "Date range",
}: {
  value: string;
  change: (v: string) => void;
  label?: string;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => change(e.target.value)}
    >
      <option value="month">This month</option>
      <option value="last-month">Last month</option>
      <option value="year">This financial year</option>
      <option value="all">All dates</option>
    </select>
  );
}
export function NavigationIcon({ name }: { name: string }) {
  const paths: Record<string, ReactNode> = {
    home: (
      <>
        <path d="m3 10 7-6 7 6v8H6v-8" />
        <path d="M9 18v-5h3v5" />
      </>
    ),
    clients: (
      <>
        <circle cx="8" cy="7" r="3" />
        <path d="M2 18v-2a6 6 0 0 1 12 0v2M14 4a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5" />
      </>
    ),
    invoices: (
      <>
        <rect x="5" y="2" width="12" height="17" rx="1" />
        <path d="M8 6h6M8 10h6M8 14h4" />
      </>
    ),
    profile: (
      <>
        <circle cx="10" cy="10" r="8" />
        <circle cx="10" cy="7" r="2.5" />
        <path d="M5 16a5 5 0 0 1 10 0" />
      </>
    ),
    settings: (
      <>
        <circle cx="10" cy="10" r="6" />
        <circle cx="10" cy="10" r="2" />
        <path d="M10 1v3m0 12v3M1 10h3m12 0h3M4 4l2 2m8 8 2 2M4 16l2-2m8-8 2-2" />
      </>
    ),
  };
  return (
    <svg
      className="nav-icon"
      aria-hidden="true"
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[name]}
    </svg>
  );
}
