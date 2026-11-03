import { useEffect, useId, useRef, useState } from "react";
import type { Client, ClientPage } from "./contracts";
import { api, query } from "./api";
import { ErrorNotice } from "./ui";

export function ClientSelect({
  selectedId,
  selectedName,
  onChange,
  error,
}: {
  selectedId: string | null;
  selectedName: string;
  onChange: (client: Client | null) => void;
  error?: string;
}) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [active, setActive] = useState(-1);
  const [attempt, setAttempt] = useState(0);
  const requestKey = JSON.stringify([search, attempt]);
  const [result, setResult] = useState<{
    key: string;
    page?: ClientPage;
    error?: unknown;
  }>();
  const current = result?.key === requestKey ? result : undefined;
  const items = current?.page?.items ?? [];

  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  useEffect(() => {
    if (!open) return;
    let live = true;
    const timer = setTimeout(() => {
      api
        .clients(query({ search, page_size: 100 }))
        .then((page) => {
          if (live) setResult({ key: requestKey, page });
        })
        .catch((error) => {
          if (live) setResult({ key: requestKey, error });
        });
    }, 200);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [open, requestKey, search]);
  useEffect(() => {
    if (open && active >= 0)
      document
        .getElementById(`${id}-option-${active}`)
        ?.scrollIntoView({ block: "nearest" });
  }, [active, id, open]);

  useEffect(() => {
    if (open) popup.current?.scrollIntoView({ block: "nearest" });
  }, [open, current?.page, current?.error]);

  function close() {
    setOpen(false);
    trigger.current?.focus();
  }
  function choose(client: Client | null) {
    onChange(client);
    close();
  }
  return (
    <div
      className="field client-select"
      ref={root}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <span id={`${id}-label`}>Client</span>
      <button
        ref={trigger}
        type="button"
        role="combobox"
        className="client-select-trigger"
        aria-labelledby={`${id}-label`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-popup` : undefined}
        aria-invalid={!!error}
        aria-describedby={error ? `${id}-error` : undefined}
        onClick={() => {
          setSearch("");
          setResult(undefined);
          setActive(-1);
          setOpen((value) => !value);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setSearch("");
            setResult(undefined);
            setActive(-1);
            setOpen(true);
          }
        }}
      >
        <span className={selectedId ? "" : "muted"}>
          {selectedId ? selectedName : "Select a client"}
        </span>
        <svg
          aria-hidden="true"
          viewBox="0 0 20 20"
          width="16"
          height="16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
        >
          <path d="m5 7 5 5 5-5" />
        </svg>
      </button>
      {error && (
        <small id={`${id}-error`} className="error-text">
          {error}
        </small>
      )}
      {open && (
        <div
          ref={popup}
          className="client-select-popup"
          id={`${id}-popup`}
          role="dialog"
          aria-label="Choose client"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              close();
            }
          }}
        >
          <div className="client-select-search">
            <input
              ref={input}
              role="combobox"
              aria-label="Search clients"
              placeholder="Search clients…"
              value={search}
              autoComplete="off"
              aria-autocomplete="list"
              aria-expanded="true"
              aria-controls={`${id}-options`}
              aria-activedescendant={
                active >= 0 && active < items.length
                  ? `${id}-option-${active}`
                  : undefined
              }
              onChange={(event) => {
                setSearch(event.target.value);
                setActive(-1);
              }}
              onKeyDown={(event) => {
                if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                  event.preventDefault();
                  if (items.length)
                    setActive((value) =>
                      event.key === "ArrowDown"
                        ? (value + 1) % items.length
                        : (value <= 0 ? items.length : value) - 1,
                    );
                } else if (event.key === "Enter") {
                  event.preventDefault();
                  const client =
                    items[active] ??
                    (items.length === 1 ? items[0] : undefined);
                  if (client) choose(client);
                }
              }}
            />
          </div>
          {!current && (
            <p className="client-select-message" role="status">
              Loading clients…
            </p>
          )}
          <ErrorNotice
            error={current?.error}
            retry={() => setAttempt((value) => value + 1)}
          />
          {current?.page && !items.length && (
            <p className="client-select-message" role="status">
              No clients found
            </p>
          )}
          <ul
            role="listbox"
            aria-label="Clients"
            id={`${id}-options`}
            className="client-select-options"
          >
            {items.map((client, index) => (
              <li role="none" key={client.id}>
                <button
                  type="button"
                  role="option"
                  id={`${id}-option-${index}`}
                  aria-selected={client.id === selectedId}
                  tabIndex={-1}
                  className={index === active ? "highlighted" : ""}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => choose(client)}
                >
                  <span>
                    <strong>{client.display_name}</strong>
                    {client.contact?.email && (
                      <small>{client.contact.email}</small>
                    )}
                  </span>
                  {client.id === selectedId && (
                    <span aria-hidden="true">✓</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
          {current?.page && current.page.total > items.length && (
            <p className="client-select-message">
              Search to narrow the results.
            </p>
          )}
          {selectedId && (
            <button
              type="button"
              className="client-select-clear"
              onClick={() => choose(null)}
            >
              Clear selection
            </button>
          )}
        </div>
      )}
    </div>
  );
}
