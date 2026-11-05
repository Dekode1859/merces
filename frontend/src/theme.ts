import { ActionIcon, Button, Checkbox, Combobox, Input, InputWrapper, Select, createTheme } from "@mantine/core";

export const theme = createTheme({
  primaryColor: "forest",
  primaryShade: 7,
  colors: {
    forest: [
      "#f0f6f2", "#e0ede4", "#bdd8c7", "#97c2a8", "#70ab89",
      "#51966e", "#3c8059", "#246244", "#184b35", "#103c29",
    ],
  },
  fontFamily: '"Segoe UI", Arial, sans-serif',
  black: "#26332d",
  fontSizes: { xs: "12px", sm: "14px", md: "14px", lg: "16px", xl: "20px" },
  defaultRadius: "md",
  radius: { sm: "6px", md: "8px", lg: "12px" },
  respectReducedMotion: true,
  components: {
    Button: Button.extend({
      defaultProps: { variant: "default", size: "md" },
      styles: { root: { fontWeight: 600 }, label: { gap: 8 } },
    }),
    ActionIcon: ActionIcon.extend({ defaultProps: { size: 42, radius: "md" } }),
    Input: Input.extend({ defaultProps: { size: "md" } }),
    InputWrapper: InputWrapper.extend({
      styles: {
        label: { marginBottom: 8, fontSize: 13, fontWeight: 500 },
        error: { marginTop: 8 },
      },
    }),
    Select: Select.extend({
      defaultProps: { size: "md", allowDeselect: false, checkIconPosition: "right" },
    }),
    Combobox: Combobox.extend({
      defaultProps: { size: "md", shadow: "md", offset: 6 },
      styles: {
        dropdown: { padding: 6, borderRadius: 10 },
        option: { padding: "10px 12px", borderRadius: 6, fontSize: 14 },
      },
    }),
    Checkbox: Checkbox.extend({ defaultProps: { size: "sm", radius: "sm" } }),
  },
});
