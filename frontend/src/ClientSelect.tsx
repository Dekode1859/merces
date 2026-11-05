import { useEffect, useId, useState } from "react";
import { Button, Combobox, Group, Input, InputBase, Loader, ScrollArea, Text, useCombobox } from "@mantine/core";
import type { Client, ClientPage } from "./contracts";
import { api, query } from "./api";
import { ErrorNotice } from "./ui";

export function ClientSelect({ selectedId, selectedName, onChange, error }: {
  selectedId: string | null;
  selectedName: string;
  onChange: (client: Client | null) => void;
  error?: string;
}) {
  const id = useId();
  const [search, setSearch] = useState("");
  const [attempt, setAttempt] = useState(0);
  const combobox = useCombobox({
    onDropdownOpen: () => combobox.focusSearchInput(),
    onDropdownClose: (source) => {
      combobox.resetSelectedOption();
      if (source === "keyboard") combobox.focusTarget();
      setSearch("");
      setResult(undefined);
    },
  });
  const open = combobox.dropdownOpened;
  const requestKey = JSON.stringify([search, attempt]);
  const [result, setResult] = useState<{ key: string; page?: ClientPage; error?: unknown }>();
  const current = result?.key === requestKey ? result : undefined;
  const items = current?.page?.items ?? [];

  useEffect(() => {
    if (!open) return;
    let live = true;
    const timer = setTimeout(() => {
      api.clients(query({ search, page_size: 100 }))
        .then((page) => { if (live) setResult({ key: requestKey, page }); })
        .catch((error) => { if (live) setResult({ key: requestKey, error }); });
    }, 200);
    return () => { live = false; clearTimeout(timer); };
  }, [open, requestKey, search]);

  function choose(client: Client | null) {
    onChange(client);
    combobox.closeDropdown();
    combobox.focusTarget();
  }

  return (
    <Combobox store={combobox} keepMounted={false}
      onOptionSubmit={(value) => {
        const client = items.find((item) => item.id === value);
        if (client) choose(client);
      }}>
      <Combobox.Target targetType="button" withExpandedAttribute>
        <InputBase component="button" type="button" pointer label="Client" id={id}
          className="field" error={error} rightSection={<Combobox.Chevron />}
          rightSectionPointerEvents="none" onClick={() => combobox.toggleDropdown()}>
          {selectedId ? selectedName : <Input.Placeholder>Select a client</Input.Placeholder>}
        </InputBase>
      </Combobox.Target>
      <Combobox.Dropdown>
        <div role="dialog" aria-label="Choose client"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) combobox.closeDropdown();
          }}>
        <Combobox.Search value={search} role="combobox" aria-expanded="true" aria-label="Search clients" placeholder="Search clients…"
          onChange={(event) => {
            combobox.resetSelectedOption();
            setSearch(event.currentTarget.value);
          }} />
        {!current && <Group gap="xs" p="sm" role="status"><Loader size="xs" /><Text size="sm">Loading clients…</Text></Group>}
        <div onMouseDown={(event) => event.preventDefault()}>
          <ErrorNotice error={current?.error} retry={() => setAttempt((value) => value + 1)} />
        </div>
        <Combobox.Options aria-label="Clients">
          <ScrollArea.Autosize mah={240} type="auto">
            {current?.page && !items.length && <Combobox.Empty>No clients found</Combobox.Empty>}
            {items.map((client) => (
              <Combobox.Option key={client.id} value={client.id} active={client.id === selectedId}
                aria-selected={client.id === selectedId}>
                <Group justify="space-between" wrap="nowrap">
                  <div className="client-option">
                    <Text size="sm" fw={500}>{client.display_name}</Text>
                    {client.contact?.email && <Text size="xs" c="dimmed">{client.contact.email}</Text>}
                  </div>
                  {client.id === selectedId && <span aria-hidden="true">✓</span>}
                </Group>
              </Combobox.Option>
            ))}
          </ScrollArea.Autosize>
        </Combobox.Options>
        {current?.page && current.page.total > items.length && <Text size="xs" c="dimmed" p="sm">Search to narrow the results.</Text>}
        {selectedId && <Combobox.Footer>
          <Button variant="subtle" fullWidth onMouseDown={(event) => event.preventDefault()} onClick={() => choose(null)}>Clear selection</Button>
        </Combobox.Footer>}
        </div>
      </Combobox.Dropdown>
    </Combobox>
  );
}
