import type { Locator } from "@playwright/test";

export async function chooseOption(field: Locator, label: string) {
  await field.click();
  if (await field.getAttribute("readonly") === null) await field.fill(label);
  await field.page().getByRole("option", { name: label, exact: true }).click();
}
