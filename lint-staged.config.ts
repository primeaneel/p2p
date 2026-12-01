import { defineConfig } from "lint-staged/config";

export default defineConfig({
  "*.ts": ["oxfmt --write", "oxlint --fix"],
  "*.{json,jsonc,md,mdx,yml,yaml,toml,html}": ["oxfmt --write"],

  "*.py": [
    "uv run ruff format",
    "uv run ruff check --fix",
    () => "uv lock",
    () => "uv run ty check",
    () => "uv run pytest",
  ],
});
