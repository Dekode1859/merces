import { Alert, Button, Group, Stack, Text } from "@mantine/core";
import { useEffect, useState } from "react";
import { Modal } from "./ui";

const updateUrl = "/api/desktop/update";

export function DesktopUpdate({ allowed, hasUnsavedWork }: {
  allowed: boolean;
  hasUnsavedWork: () => boolean;
}) {
  const [version, setVersion] = useState<string>();
  const [confirmation, setConfirmation] = useState<{ dirty: boolean }>();
  const [installing, setInstalling] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    const abort = new AbortController();
    let timer: number | undefined;
    async function check() {
      try {
        const response = await fetch(updateUrl, { cache: "no-store", signal: abort.signal });
        if (!response.ok) return;
        const update = await response.json();
        if (abort.signal.aborted) return;
        if (update.status === "checking") timer = window.setTimeout(() => void check(), 1000);
        if (update.status === "available") setVersion(update.version);
      } catch {
        // A startup check should never interrupt work.
      }
    }
    void check();
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, []);

  async function install() {
    setInstalling(true);
    setError(false);
    try {
      const response = await fetch(updateUrl, { method: "POST" });
      if (!response.ok) throw new Error("Update could not be prepared.");
    } catch {
      setError(true);
      setInstalling(false);
    }
  }

  if (!version || !allowed) return null;
  return (
    <>
      <Alert className="notice" role="status">
        <Group justify="space-between" gap="xs">
          <Text size="sm" fw={600}>Merces {version} is available</Text>
          <Button size="compact-sm" variant="light" onClick={() => {
            setError(false);
            setConfirmation({ dirty: hasUnsavedWork() });
          }}>Update and restart</Button>
        </Group>
      </Alert>
      {confirmation && (
        <Modal
          title="Update and restart Merces"
          close={() => setConfirmation(undefined)}
          dismissible={!installing}
        >
          <Stack gap="md">
            <Text size="sm">
              {confirmation.dirty
                ? "Your invoice has unsaved changes. Cancel and save your work, or continue and discard those changes."
                : "Merces will close and reopen after the update."}
            </Text>
            {installing && <Text role="status" size="sm">Downloading and verifying the update…</Text>}
            {error && <Alert role="alert" color="red">Merces could not download or verify the update. Try again.</Alert>}
            <Group justify="flex-end" gap="xs">
              <Button variant="default" disabled={installing} onClick={() => setConfirmation(undefined)}>
                Cancel
              </Button>
              <Button loading={installing} onClick={() => void install()}>
                {confirmation.dirty ? "Discard changes and update" : "Update and restart"}
              </Button>
            </Group>
          </Stack>
        </Modal>
      )}
    </>
  );
}
