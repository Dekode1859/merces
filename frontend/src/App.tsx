import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { Client, Draft, Invoice, SettingsPatch } from "./contracts";
import { Auth, Landing } from "./Auth";
import { Editor } from "./Editor";
import { ClientForm, Profile, Settings } from "./Profiles";
import {
  ClientDetail,
  Clients,
  InvoiceList,
  Payment,
  Preview,
} from "./Workspace";
import { ErrorNotice, NavigationIcon } from "./ui";
import { WorkspacePreferences } from "./preferences";

function path() {
  return location.hash.slice(1) || "/";
}
function App() {
  const [route, setRoute] = useState(path),
    [signedIn, setSignedIn] = useState(
      () => sessionStorage.getItem("merces-session") === "active",
    ),
    [name, setName] = useState(""),
    [preferences, setPreferences] = useState<SettingsPatch>({
      locale: "en-IN",
      currency: "INR",
      date_format: "DD/MM/YYYY",
      timezone: "Asia/Kolkata",
    }),
    [epoch, setEpoch] = useState(0),
    [error, setError] = useState<unknown>(),
    [draft, setDraft] = useState<Draft | null>(null),
    [preview, setPreview] = useState<Invoice | null>(null),
    [payment, setPayment] = useState<Invoice | null>(null),
    [clientForm, setClientForm] = useState<Client | "new" | null>(null),
    [working, setWorking] = useState(false);
  const dirty = useRef(false),
    activeRoute = useRef(route);
  function navigate(next: string) {
    location.hash = next;
  }
  useEffect(() => {
    const change = () => {
      const next = path();
      if (
        dirty.current &&
        next !== activeRoute.current &&
        !window.confirm("Leave with unsaved changes?")
      ) {
        history.replaceState(null, "", `#${activeRoute.current}`);
        return;
      }
      dirty.current = false;
      activeRoute.current = next;
      setRoute(next);
      setError(null);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    if (
      !signedIn &&
      route !== "/" &&
      !["/login", "/signup", "/otp"].includes(route)
    )
      navigate("/login");
    if (signedIn && ["/", "/login", "/signup", "/otp"].includes(route))
      navigate("/home");
  }, [signedIn, route]);
  useEffect(() => {
    if (signedIn)
      api
        .me()
        .then((a) => setName(a.display_name ?? ""))
        .catch(setError);
  }, [signedIn, epoch]);
  useEffect(() => {
    if (signedIn) api.settings().then(setPreferences).catch(setError);
  }, [signedIn, epoch]);
  useEffect(() => {
    if (!signedIn || !route.startsWith("/draft/")) return;
    let active = true;
    Promise.resolve()
      .then(() => {
        if (active) {
          setWorking(true);
          setDraft(null);
        }
        return api.draft(route.split("/")[2]);
      })
      .then((d) => {
        if (active) setDraft(d);
      })
      .catch((e) => {
        if (active) setError(e);
      })
      .finally(() => {
        if (active) setWorking(false);
      });
    return () => {
      active = false;
    };
  }, [signedIn, route]);
  async function create(clientId?: string) {
    setWorking(true);
    setError(null);
    try {
      const d = await api.createDraft(clientId ? { client_id: clientId } : {});
      setDraft(d);
      navigate(`/draft/${d.id}`);
    } catch (e) {
      setError(e);
    } finally {
      setWorking(false);
    }
  }
  async function open(invoice: Invoice) {
    setError(null);
    try {
      setPreview(await api.invoice(invoice.id));
    } catch (e) {
      setError(e);
    }
  }
  function resume(d: Draft) {
    navigate(`/draft/${d.id}`);
  }
  const refresh = () => setEpoch((e) => e + 1);
  if (!signedIn) {
    if (route === "/login" || route === "/signup" || route === "/otp")
      return (
        <Auth
          key={route}
          mode={route.slice(1) as "login" | "signup" | "otp"}
          navigate={navigate}
          complete={() => {
            sessionStorage.setItem("merces-session", "active");
            setSignedIn(true);
            navigate("/home");
          }}
        />
      );
    return <Landing />;
  }
  const section = ["/", "/login", "/signup", "/otp"].includes(route)
      ? "home"
      : route.split("/")[1],
    clientId = route.startsWith("/clients/") ? route.split("/")[2] : null;
  return (
    <WorkspacePreferences value={preferences}>
      <div className="app-shell">
        <aside className="sidebar">
          <a className="brand" href="#/home">
            <span className="brand-mark" aria-hidden="true">
              m.
            </span>{" "}
            merces
          </a>
          <div className="workspace-label">Your workspace</div>
          <nav aria-label="Main navigation">
            {[
              ["home", "Home", "⌂"],
              ["clients", "Clients", "♧"],
              ["invoices", "Invoices", "▤"],
            ].map(([p, label]) => (
              <a
                key={p}
                className={section === p ? "selected" : ""}
                aria-current={section === p ? "page" : undefined}
                href={`#/${p}`}
              >
                <NavigationIcon name={p} />
                {label}
              </a>
            ))}
          </nav>
          <div className="sidebar-bottom">
            <nav aria-label="Account navigation">
              <a
                href="#/profile"
                className={section === "profile" ? "selected" : ""}
              >
                <NavigationIcon name="profile" />
                Profile
              </a>
              <a
                href="#/settings"
                className={section === "settings" ? "selected" : ""}
              >
                <NavigationIcon name="settings" />
                Settings
              </a>
            </nav>
            <div className="account-row">
              <span className="avatar">{name?.[0]?.toUpperCase() || "Y"}</span>
              <div>
                <strong>{name || "Your account"}</strong>
              </div>
              <button
                className="icon-button"
                aria-label="Log out"
                onClick={() => {
                  if (
                    dirty.current &&
                    !window.confirm("Log out with unsaved changes?")
                  )
                    return;
                  dirty.current = false;
                  sessionStorage.removeItem("merces-session");
                  setSignedIn(false);
                  setPreview(null);
                  setPayment(null);
                  navigate("/");
                }}
              >
                ↪
              </button>
            </div>
          </div>
        </aside>
        <main className="workspace">
          <div className="workspace-top">
            <span>
              {section === "draft"
                ? "Invoices / New invoice"
                : clientId
                  ? "Clients / Client details"
                  : section === "home"
                    ? "Workspace overview"
                    : section[0]?.toUpperCase() + section.slice(1)}
            </span>
          </div>
          <div className="page-content">
            <ErrorNotice error={error} retry={() => location.reload()} />
            {working && <p role="status">Opening workspace…</p>}
            {section === "home" || section === "invoices" ? (
              <InvoiceList
                key={section}
                home={section === "home"}
                name={name}
                epoch={epoch}
                open={(i) => void open(i)}
                pay={setPayment}
                resume={resume}
                create={() => {
                  if (!working) void create();
                }}
              />
            ) : section === "clients" ? (
              clientId ? (
                <ClientDetail
                  key={clientId}
                  id={clientId}
                  epoch={epoch}
                  back={() => navigate("/clients")}
                  edit={setClientForm}
                  create={(id) => void create(id)}
                  open={(i) => void open(i)}
                  pay={setPayment}
                  changed={refresh}
                />
              ) : (
                <Clients
                  newClient={() => setClientForm("new")}
                  epoch={epoch}
                  createInvoice={(id) => void create(id)}
                  openClient={(id) => navigate(`/clients/${id}`)}
                />
              )
            ) : section === "profile" ? (
              <Profile changed={refresh} />
            ) : section === "settings" ? (
              <Settings changed={refresh} />
            ) : section === "draft" && draft ? (
              <Editor
                key={draft.id}
                initial={draft}
                onDirty={(v) => {
                  dirty.current = v;
                }}
                profile={() => navigate("/profile")}
                done={(i) => {
                  dirty.current = false;
                  refresh();
                  navigate("/invoices");
                  setPreview(i);
                }}
                leave={() => {
                  dirty.current = false;
                  refresh();
                  navigate("/invoices");
                }}
              />
            ) : section === "draft" ? (
              !working &&
              !!error && (
                <div className="empty">
                  <h2>Draft could not be opened</h2>
                  <a href="#/invoices">Return to invoices</a>
                </div>
              )
            ) : (
              !working && (
                <div className="empty">
                  <h1>Page not found</h1>
                  <a href="#/home">Return home</a>
                </div>
              )
            )}
          </div>
        </main>
        {preview && (
          <Preview
            invoice={preview}
            close={() => setPreview(null)}
            pay={setPayment}
            copy={async (i, key) => {
              const result = await api.copy(i.id, key);
              setPreview(null);
              navigate(`/draft/${result.draft_id}`);
              refresh();
            }}
          />
        )}
        {payment && (
          <Payment
            invoice={payment}
            close={() => setPayment(null)}
            changed={async () => {
              refresh();
              if (preview?.id === payment.id)
                setPreview(await api.invoice(payment.id));
            }}
          />
        )}
        {clientForm && (
          <ClientForm
            client={clientForm === "new" ? undefined : clientForm}
            close={() => setClientForm(null)}
            saved={() => {
              refresh();
            }}
          />
        )}
      </div>
    </WorkspacePreferences>
  );
}
export default App;
