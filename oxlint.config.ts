import { defineConfig } from "oxlint";

export default defineConfig({
  plugins: ["typescript", "import", "react", "nextjs", "jsx-a11y"],

  categories: {
    correctness: "error",
    suspicious: "warn",
  },

  env: {
    es2025: true,
    node: true,
    browser: true,
  },

  rules: {
    "react/react-in-jsx-scope": "off",
    "nextjs/no-img-element": "warn",
    "import/no-unassigned-import": ["error", { allow: ["**/*.css"] }],
  },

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
