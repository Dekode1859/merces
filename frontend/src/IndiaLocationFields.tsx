import { Select } from "@mantine/core";
import { useEffect, useState } from "react";
import type { BillingAddress, IndianState } from "./contracts";
import { api } from "./api";
import { ErrorNotice } from "./ui";

export function IndiaLocationFields({ address, change, errors }: {
  address: BillingAddress;
  change: (address: BillingAddress) => void;
  errors?: Record<string, string>;
}) {
  const [states, setStates] = useState<IndianState[]>();
  const [error, setError] = useState<unknown>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    api.indiaLocations().then((data) => {
      if (active) { setStates(data); setError(null); }
    }).catch((error) => { if (active) setError(error); });
    return () => { active = false; };
  }, [attempt]);

  const state = address.state ?? "";
  const city = address.city ?? "";
  const selectedState = states?.find((item) => item.name === state);
  const cities = (state ? selectedState ? [selectedState] : [] : states ?? [])
    .flatMap((item) => item.cities.map((city) => ({ city, state: item.name })))
    .sort((a, b) => a.city.localeCompare(b.city) || a.state.localeCompare(b.state));
  const selection = city ? JSON.stringify([state, city]) : "";
  const cityListed = cities.some((item) => item.city === city && item.state === state);
  return (
    <>
      <Select
        className="field"
        label="State / Union territory"
        searchable
        disabled={!states}
        value={state || null}
        placeholder={!states && !error ? "Loading locations…" : "Select a state / union territory"}
        error={errors?.["billing_address.state"]}
        nothingFoundMessage="No matching states"
        data={[
          { value: "", label: "All states / union territories" },
          ...(state && !selectedState ? [{ value: state, label: `${state} (saved)` }] : []),
          ...(states ?? []).map((item) => ({ value: item.name, label: item.name })),
        ]}
        onChange={(value) => {
          if (value === null) return;
          const compatible = states?.find((item) => item.name === value)?.cities.includes(city);
          change({ ...address, state: value, city: compatible ? city : "" });
        }}
      />
      <Select
        className="field"
        label="City"
        searchable
        limit={50}
        disabled={!states}
        value={selection || null}
        placeholder={!states && !error ? "Loading locations…" : "Select a city"}
        error={errors?.["billing_address.city"]}
        nothingFoundMessage="No matching cities"
        data={[
          { value: "", label: "No city selected" },
          ...(city && !cityListed ? [{ value: selection, label: `${city} (saved)` }] : []),
          ...cities.map((item) => ({
            value: JSON.stringify([item.state, item.city]),
            label: state ? item.city : `${item.city} — ${item.state}`,
          })),
        ]}
        onChange={(value) => {
          if (!value) { change({ ...address, city: "" }); return; }
          const [state, city] = JSON.parse(value) as [string, string];
          change({ ...address, state, city });
        }}
      />
      <ErrorNotice error={error} retry={() => { setError(null); setAttempt((value) => value + 1); }} />
    </>
  );
}
