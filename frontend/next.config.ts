import type { NextConfig } from "next";

// Where the browser calls the backend (the same default as src/lib/api.ts).
const api = new URL(process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").origin;
const dev = process.env.NODE_ENV === "development";

// Only this site and the API. 'unsafe-inline' is needed because Next writes small inline scripts into
// the static pages; a nonce would mean rendering every page on each request. Development also needs
// eval and a websocket, for reloading on save.
const CSP = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  `connect-src 'self' ${api}${dev ? " ws:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const SECURITY_HEADERS = [
  { key: "Content-Security-Policy", value: CSP },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

const config: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Browsers ask for /favicon.ico whatever the page says; serve the one icon there too.
  rewrites: async () => [{ source: "/favicon.ico", destination: "/icon.svg" }],
  headers: async () => [{ source: "/:path*", headers: SECURITY_HEADERS }],
};

export default config;
