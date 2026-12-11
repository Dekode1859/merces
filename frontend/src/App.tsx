import { ActionIcon, Alert, Menu, Tooltip, useComputedColorScheme, useMantineColorScheme } from "@mantine/core";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { privateCache } from "./private-cache";
import { LOCAL_MODE, OIDC_MODE, resetSession, sessionInfo, signOut } from "./session";
import type { Client, Draft, Invoice, SettingsPatch } from "./contracts";
import { Auth, Landing } from "./Auth";
import { Editor } from "./Editor";
import { NewInvoice } from "./NewInvoice";
import { DesktopUpdate } from "./DesktopUpdate";
import { FinalizationRecovery } from "./FinalizationRecovery";
import {
  clearDraftRecovery, clearFinalization, latestFinalization, readDraftRecovery, readFinalization, saveDraftRecovery,
  type DraftRecovery, type FinalizationCommand,
} from "./invoice-recovery";
import { ClientForm, Profile, Settings } from "./Profiles";
import {
  ClientDetail,
  Clients,
  InvoiceList,
  Payment,
  Preview,
} from "./Workspace";
import { ErrorNotice, LoadingScreen, NavigationIcon } from "./ui";
import { WorkspacePreferences } from "./preferences";

const DESKTOP = LOCAL_MODE && import.meta.env.VITE_MERCES_DESKTOP === "true";

function path() {
  return location.hash.slice(1).split("?")[0] || "/";
}
function App() {
  const { setColorScheme } = useMantineColorScheme();
  const colorScheme = useComputedColorScheme("light");
  const [route, setRoute] = useState(path),
    [signedIn, setSignedIn] = useState(
      () => LOCAL_MODE || (!OIDC_MODE && sessionStorage.getItem("merces-session") === "active"),
    ),
    [authReady, setAuthReady] = useState(!OIDC_MODE),
    [authAttempt, setAuthAttempt] = useState(0),
    [authBusy, setAuthBusy] = useState(false),
    [themeBusy, setThemeBusy] = useState(false),
    [themeReady, setThemeReady] = useState(false),
    [authError, setAuthError] = useState<unknown>(),
    [signInNotice, setSignInNotice] = useState<string>(),
    [logoutFailed, setLogoutFailed] = useState(false),
    [name, setName] = useState(""),
    [email, setEmail] = useState(""),
    [accountId, setAccountId] = useState<string | null>(null),
    [billingSetup, setBillingSetup] = useState(DESKTOP ? "checking" : "done"),
    [preferences, setPreferences] = useState<SettingsPatch>({
      locale: "en-IN",
      date_format: "DD/MM/YYYY",
      timezone: "Asia/Kolkata",
    }),
    [epoch, setEpoch] = useState(0),
    [error, setError] = useState<unknown>(),
    [draft, setDraft] = useState<Draft | null>(null),
    [recovery, setRecovery] = useState<DraftRecovery | null>(null),
    [finalization, setFinalization] = useState<FinalizationCommand | null>(null),
    [draftAttempt, setDraftAttempt] = useState(0),
    [preview, setPreview] = useState<Invoice | null>(null),
    [payment, setPayment] = useState<Invoice | null>(null),
    [clientForm, setClientForm] = useState<Client | "new" | null>(null),
    [working, setWorking] = useState(false);
  const dirty = useRef(false),
    activeRoute = useRef(route),
    activeAccount = useRef<string | null>(null),
    captureRecovery = useRef<(() => DraftRecovery | null) | null>(null),
    loggingOut = useRef(false),
    logoutAllIntent = useRef(false);
  useEffect(() => {
    const scheme = preferences.ui_preferences?.theme ?? "system";
    setColorScheme(scheme === "system" ? "auto" : scheme);
  }, [preferences.ui_preferences?.theme, setColorScheme]);
  function navigate(next: string) {
    location.hash = next;
  }
  async function toggleTheme() {
    const previous = colorScheme;
    const theme = previous === "dark" ? "light" : "dark";
    const account = activeAccount.current;
    setThemeBusy(true);
    setColorScheme(theme);
    try {
      const settings = await api.saveSettings({ ui_preferences: { theme } });
      if (activeAccount.current === account) setPreferences(settings);
    } catch (e) {
      if (activeAccount.current === account) {
        setColorScheme(previous);
        setError(e);
      }
    } finally { setThemeBusy(false); }
  }
  function endSession() {
    history.replaceState(null, "", "#/");
    activeRoute.current = "/";
    setRoute("/");
    resetSession();
    privateCache.reset();
    sessionStorage.removeItem("merces-session");
    dirty.current = false;
    setSignedIn(false);
    setAuthReady(true);
    setAccountId(null);
    activeAccount.current = null;
    setName("");
    setEmail("");
    setPreferences({ locale: "en-IN", date_format: "DD/MM/YYYY", timezone: "Asia/Kolkata" });
    setThemeReady(false);
    setDraft(null);
    setRecovery(null);
    setFinalization(null);
    setSignInNotice(undefined);
    setPreview(null);
    setPayment(null);
    setClientForm(null);
    setError(null);
    setAuthError(null);
  }
  async function logout(all = false) {
    logoutAllIntent.current = all;
    clearDraftRecovery();
    if (!OIDC_MODE) { endSession(); return; }
    setAuthBusy(true);
    loggingOut.current = true;
    try {
      await signOut(all);
      endSession();
      setLogoutFailed(false);
    } catch (e) {
      endSession();
      setAuthError(e);
      setLogoutFailed(true);
      navigate("/login");
    } finally { loggingOut.current = false; setAuthBusy(false); }
  }
  useEffect(() => {
    if (!OIDC_MODE) return;
    let active = true;
    sessionInfo().then((session) => {
      if (!active) return;
      setSignedIn(session.authenticated);
      setAuthReady(true);
      setAuthError(null);
    }).catch((e) => {
      if (active) { setAuthError(e); setAuthReady(true); }
    });
    return () => { active = false; };
  }, [authAttempt]);
  useEffect(() => {
    if (LOCAL_MODE) return;
    const ended = (event: Event) => {
      if (event instanceof CustomEvent && event.detail === "expired" && activeAccount.current && !loggingOut.current) {
        const id = activeRoute.current.split("/")[2];
        const pending = activeRoute.current.startsWith("/draft/") && readFinalization(activeAccount.current, id);
        const checkpoint = captureRecovery.current?.() ?? (pending ? { route: activeRoute.current } : null);
        const saved = checkpoint && saveDraftRecovery(activeAccount.current, checkpoint);
        endSession();
        history.replaceState(null, "", "#/login");
        activeRoute.current = "/login";
        setRoute("/login");
        setSignInNotice(saved
          ? "Your session expired. Sign in to continue your invoice."
          : "Your session expired. Sign in to continue.");
      } else {
        clearDraftRecovery();
        endSession();
      }
    };
    window.addEventListener("merces-session-ended", ended);
    return () => window.removeEventListener("merces-session-ended", ended);
  }, []);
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
      if (activeRoute.current.startsWith("/draft/") && next !== activeRoute.current) {
        clearDraftRecovery();
        setRecovery(null);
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
    if (!authReady) return;
    if (
      !signedIn &&
      route !== "/" &&
      !["/login", "/signup", "/otp"].includes(route)
    )
      navigate("/login");
    if (signedIn && ["/", "/login", "/signup", "/otp"].includes(route))
      navigate("/home");
  }, [signedIn, route, authReady]);
  useEffect(() => {
    if (!signedIn) return;
    let active = true;
    api.me(true).then(async (a) => {
      if (!active) return;
      privateCache.bind(a.id);
      if (a.id !== activeAccount.current) {
        setDraft(null);
        setPreview(null);
        setPayment(null);
        setClientForm(null);
        const saved = readDraftRecovery(a.id);
        setRecovery(saved);
        if (saved) {
          history.replaceState(null, "", `#${saved.route}`);
          activeRoute.current = path();
          setRoute(path());
        }
      }
      activeAccount.current = a.id;
      setName(a.display_name?.trim() || "");
      setEmail(a.email ?? "");
      setAccountId(a.id);
      const settings = await api.settings();
      if (active) {
        setPreferences(settings);
        setThemeReady(true);
      }
    }).catch((e) => { if (active) setError(e); });
    return () => { active = false; };
  }, [signedIn, epoch]);
  useEffect(() => {
    if (!DESKTOP || !accountId) return;
    let active = true;
    api.issuer().then((profile) => {
      if (active) setBillingSetup(profile.display_name?.trim() ? "done" : "prompt");
    }).catch((e) => {
      if (!active) return;
      if (e instanceof ApiError && e.code === "ISSUER_PROFILE_NOT_FOUND") {
        setBillingSetup("prompt");
      } else {
        setError(e);
        setBillingSetup("done");
      }
    });
    return () => { active = false; };
  }, [accountId]);
  useEffect(() => {
    if (!signedIn || !accountId || !route.startsWith("/draft/") || route === "/draft/new") return;
    let active = true;
    queueMicrotask(async () => {
      if (!active) return;
      const id = route.split("/")[2];
      const command = readFinalization(accountId, id);
      setFinalization(command);
      setDraft(null);
      setWorking(!command);
      if (command) return;
      try {
        const current = await api.draft(id, true);
        if (active) setDraft(current);
      } catch (e) {
        if (active) setError(e);
      } finally {
        if (active) setWorking(false);
      }
    });
    return () => {
      active = false;
    };
  }, [signedIn, route, accountId, draftAttempt]);
  function issued(invoice: Invoice) {
    if (activeAccount.current !== invoice.account_id) return;
    dirty.current = false;
    clearDraftRecovery();
    setRecovery(null);
    refresh();
    navigate("/invoices");
    setPreview(invoice);
  }
  function clearRecovery() {
    clearDraftRecovery();
    setRecovery(null);
  }
  function create(clientId?: string) {
    setError(null);
    setDraft(null);
    navigate(`/draft/new${clientId ? `?client=${encodeURIComponent(clientId)}` : ""}`);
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
  if (!authReady) return <LoadingScreen silent />;
  if (!signedIn) {
    if (route === "/login" || route === "/signup" || route === "/otp")
      return (
        <>
        <ErrorNotice error={authError ?? error} retry={() => logoutFailed ? void logout(logoutAllIntent.current) : setAuthAttempt((v) => v + 1)} />
        <Auth
          key={route}
          mode={route.slice(1) as "login" | "signup" | "otp"}
          notice={signInNotice}
          navigate={navigate}
          complete={() => {
            privateCache.reset();
            sessionStorage.setItem("merces-session", "active");
            setSignedIn(true);
            navigate("/home");
          }}
        />
        </>
      );
    return <Landing />;
  }
  if (!accountId) return error
    ? <main className="loading-screen"><ErrorNotice error={error} retry={refresh} /></main>
    : <LoadingScreen />;
  if (billingSetup === "checking") return <LoadingScreen />;
  const section = ["/", "/login", "/signup", "/otp"].includes(route)
      ? "home"
      : route.split("/")[1],
    clientId = route.startsWith("/clients/") ? route.split("/")[2] : null,
    returnDraftId = new URLSearchParams(location.hash.split("?")[1]).get("draft");
  const pendingInvoice = section === "invoices" ? latestFinalization(accountId) : null;
  const showBillingSetup = section === "home" && billingSetup === "prompt";
  const dismissBillingSetup = () => setBillingSetup("done");
  return (
    <WorkspacePreferences value={preferences}>
      <div className="app-shell" key={accountId}>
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
              <span className="avatar" aria-hidden="true">{(name || email)?.[0]?.toUpperCase() || "Y"}</span>
              <div>
                <strong>{name || email || "Your account"}</strong>
                {name && email && <small>{email}</small>}
              </div>
              {!LOCAL_MODE && <Menu position="top-end" withinPortal>
                <Menu.Target>
                  <ActionIcon variant="subtle" className="icon-button" aria-label="Log out" disabled={authBusy}>↪</ActionIcon>
                </Menu.Target>
                <Menu.Dropdown>
                  <Menu.Item onClick={() => {
                    if (!dirty.current || window.confirm("Log out with unsaved changes?")) void logout();
                  }}>Log out</Menu.Item>
                  {OIDC_MODE && <Menu.Item onClick={() => {
                    if (!dirty.current || window.confirm("Log out of all devices with unsaved changes?")) void logout(true);
                  }}>Log out of all devices</Menu.Item>}
                </Menu.Dropdown>
              </Menu>}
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
            <div className="workspace-tools">
              <span className="mobile-account" title={[name, email].filter(Boolean).join(" · ")}>
                {name || email || "Your account"}
              </span>
              <Tooltip label={`Switch to ${colorScheme === "dark" ? "light" : "dark"} mode`}>
                <ActionIcon variant="subtle" color="var(--green)"
                  aria-label={`Switch to ${colorScheme === "dark" ? "light" : "dark"} mode`}
                  disabled={themeBusy || !themeReady} onClick={() => void toggleTheme()}>
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    {colorScheme === "dark" ? <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5" /></>
                      : <path d="M20.5 13.1A8.5 8.5 0 0 1 10.9 3.5a8.5 8.5 0 1 0 9.6 9.6Z" />}
                  </svg>
                </ActionIcon>
              </Tooltip>
            </div>
          </div>
          <div className="page-content">
            <ErrorNotice error={error} retry={() => location.reload()} />
            {import.meta.env.VITE_MERCES_DESKTOP_UPDATES === "true" && <DesktopUpdate
              allowed={!showBillingSetup && !working && !finalization && !clientForm && !payment && !preview
                && ["home", "clients", "invoices", "draft"].includes(section)}
              hasUnsavedWork={() => dirty.current}
            />}
            {working && <p role="status">Opening workspace…</p>}
            {pendingInvoice && <Alert className="notice" title="Invoice finalization needs a check">
              <a href={`#/draft/${pendingInvoice.draftId}`}>Check finalization</a>
            </Alert>}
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
              <Profile changed={refresh} continueInvoice={returnDraftId
                ? () => navigate(`/draft/${encodeURIComponent(returnDraftId)}`)
                : undefined} />
            ) : section === "settings" ? (
              <Settings changed={refresh} />
            ) : section === "draft" && route === "/draft/new" ? (
              <NewInvoice
                account={accountId}
                captureRecovery={captureRecovery}
                clearRecovery={clearRecovery}
                recovery={recovery?.route.startsWith("/draft/new") ? recovery.edits : undefined}
                onDirty={(value) => { dirty.current = value; }}
                profile={(id) => { dirty.current = false; navigate(`/profile?draft=${encodeURIComponent(id)}`); }}
                persisted={(id) => {
                  // Update reload/bookmark behavior without remounting the editor
                  // while a save may still be merging edits made in flight.
                  const next = `/draft/${id}`;
                  history.replaceState(null, "", `#${next}`);
                  activeRoute.current = next;
                }}
                done={issued}
                leave={() => { clearDraftRecovery(); setRecovery(null); dirty.current = false; refresh(); navigate("/invoices"); }}
              />
            ) : section === "draft" && finalization && route === `/draft/${finalization.draftId}` ? (
              <FinalizationRecovery key={finalization.draftId} command={finalization}
                issued={(invoice) => {
                  clearFinalization(accountId, finalization.draftId);
                  issued(invoice);
                }}
                resume={(e) => {
                  clearFinalization(accountId, finalization.draftId);
                  setFinalization(null);
                  setError(e);
                  setDraftAttempt((value) => value + 1);
                }}
              />
            ) : section === "draft" && draft && route === `/draft/${draft.id}` ? (
              <Editor
                key={draft.id}
                account={accountId}
                captureRecovery={captureRecovery}
                clearRecovery={clearRecovery}
                recovery={recovery?.route === route ? recovery.edits : undefined}
                initial={draft}
                onDirty={(v) => {
                  dirty.current = v;
                }}
                profile={(id) => { dirty.current = false; navigate(`/profile?draft=${encodeURIComponent(id)}`); }}
                done={issued}
                leave={() => {
                  clearDraftRecovery();
                  setRecovery(null);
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
        {showBillingSetup && <Profile changed={refresh} dismissOnboarding={dismissBillingSetup} />}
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
