// The design rules that a reviewer would otherwise check by eye: text colours are readable on the
// surfaces they are used on, and components only use values from theme.css.

import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");
const theme = readFileSync(join(SRC, "app", "theme.css"), "utf8");
const colors = Object.fromEntries([...theme.matchAll(/--color-([a-z-]+): (#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]]));

function luminance(hex: string): number {
  const channel = (i: number) => {
    const c = parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(1) + 0.0722 * channel(2);
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(colors[a]!), luminance(colors[b]!)].sort((x, y) => y - x);
  return (light! + 0.05) / (dark! + 0.05);
}

describe("colour contrast (WCAG AA)", () => {
  const TEXT: [string, string[]][] = [
    ["ink", ["paper", "card", "field", "leaf-soft", "turmeric-soft", "chili-soft", "turmeric"]],
    ["muted", ["paper", "card", "field", "leaf-soft"]],
    ["leaf-deep", ["paper", "card", "leaf-soft"]],
    ["chili", ["paper", "card", "field"]],
    ["on-leaf", ["leaf", "leaf-deep"]],
  ];
  it.each(TEXT.flatMap(([fg, backgrounds]) => backgrounds.map((bg) => [fg, bg])))("%s on %s is at least 4.5:1", (fg, bg) => {
    expect(contrast(fg!, bg!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(["paper", "card", "field"])("control outlines stand out from %s (3:1)", (bg) => {
    expect(contrast("edge", bg)).toBeGreaterThanOrEqual(3);
  });
});

describe("components use the theme", () => {
  const files = readdirSync(SRC, { recursive: true, encoding: "utf8" }).filter((f) => f.endsWith(".tsx"));

  it("finds the components", () => {
    expect(files.length).toBeGreaterThan(10);
  });

  // The browser's theme-color tag needs a literal, so it is checked against the theme instead.
  it("tints the browser with the page colour", () => {
    expect(readFileSync(join(SRC, "app", "layout.tsx"), "utf8")).toContain(`themeColor: "${colors.paper}"`);
  });

  it.each(files)("%s has no colour or size of its own", (file) => {
    const code = readFileSync(join(SRC, file), "utf8")
      .replace(/themeColor: "#[0-9a-f]{6}"/, "")
      // state selectors like aria-[current=page] and grid templates are layout and logic, not style
      .replace(/\b(aria|data)-\[[^\]]*\]|grid-(cols|rows)-\[[^\]]*\]/g, "");
    expect(code).not.toMatch(/#[0-9a-fA-F]{6}\b|rgba?\(/); // no colours of its own
    expect(code).not.toMatch(/\b[a-z-]+-\[[^\]]+\]/); // no made-up values like w-[13px]
  });
});
