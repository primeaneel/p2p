import { defineConfig } from "oxlint";

export default defineConfig({
  plugins: ["typescript", "import"],

  categories: {
    correctness: "error",
    suspicious: "warn",
  },

  env: {
    es2025: true,
    node: true,
  },

  ignorePatterns: [
    "node_modules/**",
    "dist/**",
    "build/**",
    "coverage/**",
    "_apps/api/generated/**",
  ],
});
