import { NativeSelect } from "@mantine/core";
import { useEffect, useId, useState } from "react";
import type { BillingAddress, IndianState } from "./contracts";
import { api } from "./api";
import { ErrorNotice } from "./ui";

export function IndiaLocationFields({ address, change, errors }: {
  address: BillingAddress;
  change: (address: BillingAddress) => void;
  errors?: Record<string, string>;
}) {
  const id = useId();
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
      <label className="field">
        <span id={`${id}-state-label`}>State / Union territory</span>
        <NativeSelect
          aria-labelledby={`${id}-state-label`}
          aria-invalid={!!errors?.["billing_address.state"]}
          aria-describedby={errors?.["billing_address.state"] ? `${id}-state-error` : undefined}
          disabled={!states}
          value={state}
          onChange={(event) => {
            const next = event.target.value;
            const compatible = states?.find((item) => item.name === next)?.cities.includes(city);
            change({ ...address, state: next, city: compatible ? city : "" });
          }}
        >
          <option value="">{!states && !error ? "Loading locations…" : "Select a state / union territory"}</option>
          {state && !selectedState && <option value={state}>{state} (saved)</option>}
          {states?.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
        </NativeSelect>
        {errors?.["billing_address.state"] && <small className="error-text" id={`${id}-state-error`}>{errors["billing_address.state"]}</small>}
      </label>
      <label className="field">
        <span id={`${id}-city-label`}>City</span>
        <NativeSelect
          aria-labelledby={`${id}-city-label`}
          aria-invalid={!!errors?.["billing_address.city"]}
          aria-describedby={errors?.["billing_address.city"] ? `${id}-city-error` : undefined}
          disabled={!states}
          value={selection}
          onChange={(event) => {
            if (!event.target.value) { change({ ...address, city: "" }); return; }
            const [state, city] = JSON.parse(event.target.value) as [string, string];
            change({ ...address, state, city });
          }}
        >
          <option value="">{!states && !error ? "Loading locations…" : "Select a city"}</option>
          {city && !cityListed && <option value={selection}>{city} (saved)</option>}
          {cities.map((item) => <option key={JSON.stringify([item.state, item.city])} value={JSON.stringify([item.state, item.city])}>
            {state ? item.city : `${item.city} — ${item.state}`}
          </option>)}
        </NativeSelect>
        {errors?.["billing_address.city"] && <small className="error-text" id={`${id}-city-error`}>{errors["billing_address.city"]}</small>}
      </label>
      <ErrorNotice error={error} retry={() => { setError(null); setAttempt((value) => value + 1); }} />
    </>
  );
}
