import type { NextConfig } from "next";

// Static files only: no route handlers, server actions or middleware. FastAPI is the
// only server. /v1 is on the same address (scripts/serve.mjs here, Nginx in production).
//
// In development Next.js listens on a port of its own behind scripts/serve.mjs and prints
// that address. It has no /v1 and the backend does not accept its origin, so a page opened
// there is sent to the dashboard's address, which serve.mjs passes in.
const address = process.env.VIGILVOICE_DEV_ADDRESS;
const internalPort = process.env.VIGILVOICE_DEV_INTERNAL_PORT;

const config: NextConfig = {
  output: "export",
  devIndicators: false,
  agentRules: false,
  images: { unoptimized: true },
  ...(address && internalPort ? {
    redirects: async () => [{
      source: "/:path*",
      has: [{ type: "header" as const, key: "host", value: `(?:localhost|127\\.0\\.0\\.1):${internalPort}` }],
      destination: `${address}/:path*`,
      permanent: false,
    }],
  } : {}),
};

export default config;
