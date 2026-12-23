"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";

import { summarySentence } from "@/components/signup/Motivation";
import { CheckIcon } from "@/components/icons";
import type { Summary } from "@/lib/useSummary";

/** The moment between "Create account" and the chat. */
export function MenuReady({ summary }: { summary: Summary | null }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []); // the button that was pressed is gone
  return (
    <section className="card rise flex flex-col items-center gap-3 p-8 text-center">
      <span className="pop grid size-14 place-items-center rounded-full bg-turmeric">
        <CheckIcon className="size-8" />
      </span>
      <h2 ref={heading} tabIndex={-1} className="text-2xl font-bold text-leaf-deep focus-visible:shadow-none focus-visible:outline-none">Your menu is ready</h2>
      {summary && <p>{summarySentence(summary)}</p>}
      <Link href="/chat" className="text-link inline-flex min-h-11 items-center">Open the chat</Link>
    </section>
  );
}
