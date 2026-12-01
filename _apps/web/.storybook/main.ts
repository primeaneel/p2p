import path from "node:path";
import { fileURLToPath } from "node:url";

import type { StorybookConfig } from "@storybook/react-vite";
import tailwindcss from "@tailwindcss/vite";

const dirname = path.dirname(fileURLToPath(import.meta.url));

const config: StorybookConfig = {
  stories: ["../src/**/*.stories.@(ts|tsx)"],
  framework: {
    name: "@storybook/react-vite",
    options: {},
  },
  viteFinal: (viteConfig) => {
    viteConfig.plugins = [...(viteConfig.plugins ?? []), tailwindcss()];
    viteConfig.resolve = {
      ...viteConfig.resolve,
      alias: {
        ...(viteConfig.resolve?.alias ?? {}),
        "@": path.resolve(dirname, "../src"),
        "@generated": path.resolve(dirname, "../generated"),
        "next/navigation": path.resolve(dirname, "./mocks/next-navigation.ts"),
        "next/link": path.resolve(dirname, "./mocks/next-link.tsx"),
      },
    };
    return viteConfig;
  },
};

export default config;
