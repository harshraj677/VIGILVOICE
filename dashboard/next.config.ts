import type { NextConfig } from "next";

// Static files only: no route handlers, server actions or middleware. FastAPI is the
// only server. /v1 is on the same address (scripts/serve.mjs here, Nginx in production).
const config: NextConfig = {
  output: "export",
  devIndicators: false,
  agentRules: false,
  images: { unoptimized: true },
};

export default config;
