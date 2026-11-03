import { createContext } from "react";
import type { SettingsPatch } from "./contracts";

export const WorkspacePreferences = createContext<SettingsPatch>({
  locale: "en-IN",
  date_format: "DD/MM/YYYY",
  timezone: "Asia/Kolkata",
});
