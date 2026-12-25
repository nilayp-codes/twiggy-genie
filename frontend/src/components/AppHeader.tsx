"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { LeafMark } from "@/components/icons";
import { useToken } from "@/lib/hooks";
import { signOut } from "@/lib/session";

/** `compact` leaves only the mark on a phone (the name is still read out). */
export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="flex min-h-11 min-w-11 items-center gap-2 rounded-sm">
      <LeafMark />
      <span className={`font-display text-xl font-bold whitespace-nowrap text-leaf-deep ${compact ? "max-sm:sr-only" : ""}`}>Twiggy Genie</span>
    </Link>
  );
}

const LINK = "inline-flex min-h-11 items-center rounded-full px-2 text-sm font-bold whitespace-nowrap text-leaf-deep hover:bg-leaf-soft sm:px-3";

const PAGES = [["/chat", "Chat"], ["/orders", "Orders"], ["/profile", "Profile"]] as const;

function PageLinks({ onChat }: { onChat: boolean }) {
  const path = usePathname();
  return PAGES.map(([href, label]) => (
    // the chat's own header has no room on a phone for a link to where you are
    <Link key={href} href={href} aria-current={path === href ? "page" : undefined}
      className={`${LINK} aria-[current=page]:underline aria-[current=page]:underline-offset-4 ${onChat && href === "/chat" ? "max-sm:hidden" : ""}`}>
      {label}
    </Link>
  ));
}

export function AppHeader({ start }: { start?: React.ReactNode }) {
  const token = useToken();
  const path = usePathname();
  return (
    <header className="flex min-h-14 items-center gap-2 border-b border-line bg-card/80 px-3 py-2">
      {start}
      {/* four links and the full name do not fit across a phone */}
      <Logo compact={Boolean(start) || Boolean(token)} />
      <nav aria-label="Main" className="ml-auto flex items-center">
        {token ? (
          <>
            <PageLinks onChat={path === "/chat"} />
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
