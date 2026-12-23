"use client";

// The counts shown while signing up. A failure only hides them: nothing waits for this.

import { useEffect, useState } from "react";

import { api } from "./api";
import { summaryPath, type SummaryQuery } from "./signup";
import type { CatalogSummary } from "./types";

const WAIT_MS = 250; // typing a budget or tapping several allergies asks once

/** `query` is what the numbers were counted for, so their label never runs ahead of them. */
export type Summary = { query: SummaryQuery; data: CatalogSummary };

export function useSummary(query: SummaryQuery): Summary | null {
  const [summary, setSummary] = useState<Summary | null>(null);
  const path = summaryPath(query);

  useEffect(() => {
    const abort = new AbortController();
    const timer = setTimeout(() => {
      api<CatalogSummary>(path, { auth: false, signal: abort.signal })
        .then((data) => !abort.signal.aborted && setSummary({ query, data }))
        .catch(() => !abort.signal.aborted && setSummary(null));
    }, WAIT_MS);
    return () => {
      clearTimeout(timer);
      abort.abort();
    };
    // `path` says everything in `query`, which is a new object on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  return summary;
}
