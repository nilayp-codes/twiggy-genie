"use client";

import Link from "next/link";

import { LeafMark } from "@/components/icons";
import { useToken } from "@/lib/hooks";
import { signOut } from "@/lib/session";

/** `compact` leaves only the mark on a phone (the name is still read out). */
export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="flex min-h-11 items-center gap-2 rounded-sm">
      <LeafMark />
      <span className={`font-display text-xl font-bold whitespace-nowrap text-leaf-deep ${compact ? "max-sm:sr-only" : ""}`}>Twiggy Genie</span>
    </Link>
  );
}

const LINK = "inline-flex min-h-11 items-center rounded-full px-2 text-sm font-bold whitespace-nowrap text-leaf-deep hover:bg-leaf-soft sm:px-3";

export function AppHeader({ start }: { start?: React.ReactNode }) {
  const token = useToken();
  return (
    <header className="flex min-h-14 items-center gap-2 border-b border-line bg-card/80 px-3 py-2">
      {start}
      <Logo compact={Boolean(start)} />
      <nav aria-label="Main" className="ml-auto flex items-center">
        {token ? (
          <>
            <Link href="/chat" className={`${LINK} max-sm:hidden`}>Chat</Link>
            <Link href="/profile" className={LINK}>Profile</Link>
            <button type="button" onClick={() => signOut("/")} className={LINK}>Log out</button>
          </>
        ) : (
          <>
            <Link href="/login" className={LINK}>Log in</Link>
            <Link href="/signup" className={LINK}>Sign up</Link>
          </>
        )}
      </nav>
    </header>
  );
}
