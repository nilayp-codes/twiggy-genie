import type { Metadata, Viewport } from "next";
import { Atkinson_Hyperlegible, Fraunces } from "next/font/google";

import "./globals.css";

// next/font downloads these at build time and serves them from this site.
const fraunces = Fraunces({ subsets: ["latin"], variable: "--font-fraunces" });
const atkinson = Atkinson_Hyperlegible({ subsets: ["latin"], weight: ["400", "700"], variable: "--font-atkinson" });

export const metadata: Metadata = {
  title: { default: "Twiggy Genie: order food by chatting", template: "%s · Twiggy Genie" },
  description: "Order food by chatting. Genie respects your diet and allergies, and never orders without your yes.",
};

export const viewport: Viewport = { themeColor: "#f8f3e4" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${fraunces.variable} ${atkinson.variable}`}>
      <body>
        <a href="#main" className="sr-only z-10 rounded-field bg-card font-bold focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:px-4 focus:py-2">
          Skip to content
        </a>
        {children}
      </body>
    </html>
  );
}
