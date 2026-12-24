// The security headers every page is served with (next.config.ts).

import { describe, expect, it, vi } from "vitest";

async function headersFor(api: string): Promise<Record<string, string>> {
  vi.stubEnv("NEXT_PUBLIC_API_URL", api);
  vi.stubEnv("NODE_ENV", "production");
  vi.resetModules();
  const { default: config } = await import("../../next.config");
  const [rule] = await config.headers!();
  expect(rule!.source).toBe("/:path*"); // every page and file
  vi.unstubAllEnvs();
  return Object.fromEntries(rule!.headers.map((h) => [h.key, h.value]));
}

describe("security headers", () => {
  it("allow this site and the API address, and nothing else", async () => {
    const csp = (await headersFor("https://api.example.com/")) ["Content-Security-Policy"]!;
    const rules = Object.fromEntries(csp.split("; ").map((r) => [r.split(" ")[0], r.split(" ").slice(1)]));
    expect(rules["connect-src"]).toEqual(["'self'", "https://api.example.com"]);
    expect(rules["default-src"]).toEqual(["'self'"]);
    expect(rules["font-src"]).toEqual(["'self'"]);
    expect(rules["frame-ancestors"]).toEqual(["'none'"]);
    expect(csp).not.toContain("unsafe-eval");
    expect(csp).not.toContain("*");
  });

  it("forbid sniffing and keep the referrer to the site's address", async () => {
    const headers = await headersFor("https://api.example.com");
    expect(headers["X-Content-Type-Options"]).toBe("nosniff");
    expect(headers["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
  });
});
