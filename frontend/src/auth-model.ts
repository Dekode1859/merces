// This flag bypasses only the visual auth flow. It never grants API authorization.
export const DEVELOPMENT_MODE =
  import.meta.env?.DEV === true &&
  import.meta.env.VITE_APP_MODE === "development" &&
  import.meta.env.VITE_AUTH_MODE !== "oidc";
export function validateAuth(
  email: string,
  password: string,
  confirmation?: string,
  otp?: string,
) {
  const errors: Record<string, string> = {};
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))
    errors.email = "Enter a valid email address.";
  if (password.length < 12) errors.password = "Use at least 12 characters.";
  if (confirmation !== undefined && confirmation !== password)
    errors.confirmation = "Passwords must match.";
  if (otp !== undefined) Object.assign(errors, validateOtp(otp));
  return errors;
}

export function validateOtp(otp: string): Record<string, string> {
  return /^\d{6}$/.test(otp) ? {} : { otp: "Enter the six-digit code." };
}
