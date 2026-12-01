import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  transpilePackages: ["@p2p/ui"],
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
