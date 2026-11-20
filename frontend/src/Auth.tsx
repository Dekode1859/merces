import { Alert, Button } from "@mantine/core";
import { useEffect, useState } from "react";
import { Field, LoadingScreen } from "./ui";
import { OIDC_MODE, startLogin } from "./session";

import { DEVELOPMENT_MODE, validateAuth, validateOtp } from "./auth-model";
export function Auth({
  mode,
  navigate,
  complete,
  notice,
}: {
  mode: "login" | "signup" | "otp";
  navigate: (path: string) => void;
  complete: () => void;
  notice?: string;
}) {
  if (OIDC_MODE) return <HostedAuth mode={mode} navigate={navigate} notice={notice} />;
  return <DevelopmentAuth mode={mode} navigate={navigate} complete={complete} />;
}

function HostedAuth({ mode, navigate, notice }: {
  mode: "login" | "signup" | "otp"; navigate: (path: string) => void; notice?: string;
}) {
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (busy) startLogin();
  }, [busy]);
  const code = new URLSearchParams(location.hash.split("?")[1] ?? "").get("auth_error");
  const message = code === "EMAIL_NOT_VERIFIED"
    ? "Verify your email with the sign-in provider, then try again."
    : code === "SIGN_IN_CANCELLED" ? "Sign-in was not completed. You can try again."
    : code ? "Sign-in could not be completed. Please try again." : null;
  if (busy) return <LoadingScreen />;
  return (
    <div className="auth-page">
      <a className="brand" href="#/"><span className="brand-mark" aria-hidden="true">m.</span> merces</a>
      <section className="auth-card">
        <h1>{mode === "signup" ? "Make room for your work." : "Welcome back."}</h1>
        <p>Sign in securely to access your invoice workspace.</p>
        {notice && <Alert role="status">{notice}</Alert>}
        {message && <Alert color="red" className="notice" role="alert">{message}</Alert>}
        <Button variant="filled" className="primary" onClick={() => setBusy(true)}>
          {mode === "signup" ? "Continue to create account" : "Continue to sign in"}
        </Button>
        <p className="muted">You can create an account or recover your password on the sign-in page.</p>
        <Button variant="subtle" className="text-button" onClick={() => navigate(mode === "signup" ? "/login" : "/signup")}>
          {mode === "signup" ? "Already have an account? Log in" : "Create an account"}
        </Button>
      </section>
    </div>
  );
}

function DevelopmentAuth({ mode, navigate, complete }: {
  mode: "login" | "signup" | "otp"; navigate: (path: string) => void; complete: () => void;
}) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [confirmation, setConfirmation] = useState(""),
    [otp, setOtp] = useState(""),
    [errors, setErrors] = useState<Record<string, string>>({});
  return (
    <div className="auth-page">
      <a className="brand" href="#/">
        {" "}
        <span className="brand-mark" aria-hidden="true">
          m.
        </span>{" "}
        merces
      </a>
      <section className="auth-card">
        <div className="step-label">
          {mode === "otp" ? "02 / Verify your email" : "01 / Your account"}
        </div>
        <h1>
          {mode === "signup"
            ? "Make room for your work."
            : mode === "otp"
              ? "Check your inbox."
              : "Welcome back."}
        </h1>
        <p>
          {mode === "otp"
            ? "Enter the six-digit code sent to your email."
            : mode === "signup"
              ? "Create your account to start invoicing."
              : "Log in to your invoice workspace."}
        </p>
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            const found =
              mode === "otp"
                ? validateOtp(otp)
                : validateAuth(
                    email,
                    password,
                    mode === "signup" ? confirmation : undefined,
                  );
            if (!DEVELOPMENT_MODE && Object.keys(found).length) {
              setErrors(found);
              return;
            }
            if (!DEVELOPMENT_MODE) {
              setErrors({
                form: "Sign-in is unavailable. Please try again later.",
              });
              return;
            }
            if (mode === "otp") complete();
            else navigate("/otp");
          }}
        >
          {mode === "otp" ? (
            <Field
              label="Verification code"
              value={otp}
              onChange={(e) =>
                setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))
              }
              inputMode="numeric"
              autoComplete="one-time-code"
              error={errors.otp}
            />
          ) : (
            <>
              <Field
                label="Email address"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                error={errors.email}
              />
              <Field
                label="Password"
                type="password"
                autoComplete={
                  mode === "signup" ? "new-password" : "current-password"
                }
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                error={errors.password}
              />
              {mode === "signup" && (
                <Field
                  label="Confirm password"
                  type="password"
                  autoComplete="new-password"
                  value={confirmation}
                  onChange={(e) => setConfirmation(e.target.value)}
                  error={errors.confirmation}
                />
              )}
            </>
          )}
          {errors.form && <p role="alert">{errors.form}</p>}
          <Button variant="filled" className="primary" type="submit">
            {mode === "otp" ? "Continue to workspace" : "Continue"}{" "}
            <span aria-hidden="true">→</span>
          </Button>
        </form>
        {mode !== "otp" && (
          <p className="auth-switch">
            {mode === "signup" ? "Already have an account?" : "New here?"}{" "}
            <a href={mode === "signup" ? "#/login" : "#/signup"}>
              {mode === "signup" ? "Log in" : "Create an account"}
            </a>
          </p>
        )}
      </section>
      <p className="auth-foot">Less paperwork. More billable work.</p>
    </div>
  );
}
export function Landing() {
  return (
    <div className="landing">
      <nav>
        <a className="brand" href="#/">
          <span className="brand-mark" aria-hidden="true">
            m.
          </span>{" "}
          merces
        </a>
        <div className="actions">
          <Button component="a" href="#/login">
            Log in
          </Button>
          <Button component="a" variant="filled" href="#/signup">
            Sign up <span aria-hidden="true">↗</span>
          </Button>
        </div>
      </nav>
      <main className="hero">
        <section>
          <p className="hero-kicker">For independent professionals</p>
          <h1>
            Your work.
            <br />
            Your invoice.
            <br />
            <em>All in order.</em>
          </h1>
          <p className="hero-description">
            Turn your billable work into a clear, consistent invoice. Keep your
            clients, invoices, and payments together.
          </p>
          <Button component="a" variant="filled" href="#/signup">
            Create your first invoice <span aria-hidden="true">→</span>
          </Button>
          <div className="hero-details">
            <span>Reusable client details</span>
            <span>PDFs ready to send</span>
            <span>Payment tracking</span>
          </div>
        </section>
        <div className="hero-paper" aria-label="Example invoice">
          <div className="paper-top">
            <span className="brand-mark" aria-hidden="true">
              m.
            </span>
            <span>
              INVOICE
              <br />
              <b>001</b>
            </span>
          </div>
          <div className="paper-parties">
            <div>
              <small>FROM</small>
              <strong>Your independent practice</strong>
            </div>
            <div>
              <small>BILL TO</small>
              <strong>Your next great client</strong>
            </div>
          </div>
          <div className="paper-line">
            <span>Work well done</span>
            <strong>₹24,000.00</strong>
          </div>
          <div className="paper-line">
            <span>Consultation & strategy</span>
            <strong>₹8,000.00</strong>
          </div>
          <div className="paper-total">
            <span>Total due</span>
            <strong>₹32,000.00</strong>
          </div>
          <p>Thank you for your business.</p>
          <div className="paper-stamp">Ready to send ↗</div>
        </div>
      </main>
      <footer className="landing-footer">
        <span>A little less admin. A little more time.</span>
        <span>Built around the way you work.</span>
      </footer>
    </div>
  );
}
