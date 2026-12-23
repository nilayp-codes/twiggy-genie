"use client";

// The part of the landing page that depends on who is looking. It also wakes the free server, so it
// is usually up by the time "Try a demo" is pressed.

import Link from "next/link";
import { useEffect } from "react";

import { wakeServer } from "@/lib/api";
import { useToken } from "@/lib/hooks";

export function HomeActions() {
  const token = useToken();
  useEffect(wakeServer, []);

  if (token) return <Link href="/chat" className="btn-secondary mt-6">Continue to your chat</Link>;
  return (
    <p className="mt-6 flex flex-wrap items-center gap-3">
      <Link href="/signup" className="btn-secondary">Sign up</Link>
      <Link href="/login" className="btn-secondary">Log in</Link>
    </p>
  );
}
