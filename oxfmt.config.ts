import { defineConfig } from "oxfmt";

export default defineConfig({
  semi: true,
  tabWidth: 2,
  useTabs: false,
  singleQuote: false,
  printWidth: 100,

  proseWrap: "always",
  endOfLine: "lf",

  sortImports: true,
  sortPackageJson: true,

  ignorePatterns: [
    "**/node_modules/**",
    "**/dist/**",
    "**/build/**",
    "**/coverage/**",
    "**/generated/**",
    "**/.next/**",
    "**/out/**",
    "**/*.d.ts",
  ],
});
