import fs from "node:fs";
const spec = JSON.parse(
  fs.readFileSync(
    new URL("../../backend/openapi.json", import.meta.url),
    "utf8",
  ),
);
function type(s) {
  if (s.$ref) return s.$ref.split("/").at(-1);
  if (s.enum) return s.enum.map(JSON.stringify).join(" | ");
  if (s.const !== undefined) return JSON.stringify(s.const);
  if (s.anyOf) return s.anyOf.map(type).join(" | ");
  if (s.allOf) return s.allOf.map(type).join(" & ");
  if (s.type === "array") return `Array<${type(s.items)}>`;
  if (s.type === "object" || s.properties)
    return s.properties
      ? `{ ${Object.entries(s.properties)
          .map(
            ([k, v]) =>
              `${JSON.stringify(k)}${s.required?.includes(k) ? "" : "?"}: ${type(v)}`,
          )
          .join("; ")} }`
      : `Record<string, ${typeof s.additionalProperties === "object" ? type(s.additionalProperties) : "unknown"}>`;
  return (
    {
      integer: "number",
      number: "number",
      boolean: "boolean",
      string: "string",
      null: "null",
    }[s.type] ?? "unknown"
  );
}
fs.writeFileSync(
  new URL("../src/contracts.ts", import.meta.url),
  "// Generated from backend/openapi.json. Run node scripts/generate-contracts.mjs.\n" +
    Object.entries(spec.components.schemas)
      .map(([k, v]) => `export type ${k} = ${type(v)}\n`)
      .join(""),
);
