import { defineConfig } from "orval";

export default defineConfig({
  p2pApi: {
    input: {
      target: "../../_apps/api/generated/openapi.json",
    },
    output: {
      mode: "tags-split",
      target: "./generated/endpoints",
      schemas: "./generated/model",
      client: "react-query",
      httpClient: "axios",
      clean: true,
      override: {
        mutator: {
          path: "./src/shared/api/mutator.ts",
          name: "customInstance",
        },
        query: {
          signal: true,
        },
      },
    },
  },
});
