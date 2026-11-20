import type { DraftInput } from "./contracts";

export type FinalizationCommand = { draftId: string; revision: number; key: string };
export type DraftRecovery = {
  route: string;
  edits?: { base: DraftInput; input: DraftInput };
};

const draftKey = "merces-draft-recovery";
const finalizationKey = (account: string, draft: string) => `merces-finalization:${account}:${draft}`;

export function saveDraftRecovery(account: string, recovery: DraftRecovery) {
  try {
    sessionStorage.setItem(draftKey, JSON.stringify({
      account, recovery, expires: Date.now() + 30 * 60 * 1000,
    }));
    return true;
  } catch {
    return false;
  }
}

export function readDraftRecovery(account: string): DraftRecovery | null {
  try {
    const stored = JSON.parse(sessionStorage.getItem(draftKey) ?? "null");
    if (stored?.account === account && stored.expires > Date.now()
      && /^\/draft\/(?:new(?:\?client=[\da-f-]+)?|[\da-f-]{36})$/i.test(stored.recovery?.route))
      return stored.recovery;
    clearDraftRecovery();
  } catch {
    clearDraftRecovery();
  }
  return null;
}

export function clearDraftRecovery() {
  try { sessionStorage.removeItem(draftKey); } catch { /* Storage may be blocked. */ }
}

export function readFinalization(account: string, draft: string): FinalizationCommand | null {
  try {
    const command = JSON.parse(sessionStorage.getItem(finalizationKey(account, draft)) ?? "null");
    if (command?.draftId === draft && Number.isSafeInteger(command.revision)
      && command.revision > 0 && typeof command.key === "string")
      return command;
  } catch { /* Storage may be blocked. */ }
  return null;
}

export function rememberFinalization(account: string, command: FinalizationCommand) {
  try {
    sessionStorage.setItem(finalizationKey(account, command.draftId), JSON.stringify(command));
  } catch {
    throw new Error("Allow this browser to store session data before finalizing. Your draft is saved.");
  }
}

export function clearFinalization(account: string, draft: string) {
  try { sessionStorage.removeItem(finalizationKey(account, draft)); } catch { /* Storage may be blocked. */ }
}

export function latestFinalization(account: string) {
  const prefix = finalizationKey(account, "");
  try {
    for (let index = sessionStorage.length - 1; index >= 0; index--) {
      const key = sessionStorage.key(index);
      if (key?.startsWith(prefix)) {
        const command = readFinalization(account, key.slice(prefix.length));
        if (command) return command;
      }
    }
  } catch { /* Storage may be blocked. */ }
  return null;
}
