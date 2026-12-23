"use client";

// The part of the landing page that depends on who is looking. It also wakes the free server, so it
// is usually up by the time "Try a demo" is pressed. Sign up and log in are in the header.

import Link from "next/link";
import { useEffect } from "react";

import { wakeServer } from "@/lib/api";
import { useToken } from "@/lib/hooks";

export function HomeActions() {
  const token = useToken();
  useEffect(wakeServer, []);
  return token ? <Link href="/chat" className="btn-secondary mt-6">Continue to your chat</Link> : null;
}
