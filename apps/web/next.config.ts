import path from "node:path";
import type { NextConfig } from "next";

// Container builds (infrastructure/docker/web.Dockerfile) set NEXT_OUTPUT_STANDALONE=1 to get a
// self-contained server. Local `next start` keeps the default output.
const standalone = process.env.NEXT_OUTPUT_STANDALONE === "1";

const nextConfig: NextConfig = {
  ...(standalone
    ? { output: "standalone", outputFileTracingRoot: path.join(import.meta.dirname, "../..") }
    : {}),
  cacheComponents: true,
  partialPrefetching: true,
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
