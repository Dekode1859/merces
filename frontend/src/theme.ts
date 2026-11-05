import { Button, Input, InputWrapper, NativeSelect, createTheme } from "@mantine/core";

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
  fontSizes: { xs: "12px", sm: "13px", md: "14px", lg: "16px", xl: "20px" },
  defaultRadius: "sm",
  radius: { sm: "6px", md: "8px" },
  respectReducedMotion: true,
  components: {
    Button: Button.extend({
      defaultProps: { variant: "default", size: "sm" },
      styles: {
        root: { minHeight: 42, height: "auto", paddingBlock: 10 },
        label: { whiteSpace: "normal", gap: 8 },
      },
    }),
    Input: Input.extend({
      defaultProps: { size: "md" },
      styles: { input: { minHeight: 42 } },
    }),
    InputWrapper: InputWrapper.extend({
      styles: {
        label: { marginBottom: 8, fontSize: 13 },
        error: { marginTop: 8 },
      },
    }),
    NativeSelect: NativeSelect.extend({ defaultProps: { size: "md" } }),
  },
});
