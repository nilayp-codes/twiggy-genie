"use client";

// "812 dishes you can eat": real counts from the catalog, under the choices that change them.

import { useReducedMotion } from "@/lib/hooks";
import { useCountUp } from "@/lib/useCountUp";
import type { Summary } from "@/lib/useSummary";
import { rupees } from "@/lib/words";

/** The same facts as one sentence: what a screen reader hears once the number has settled. */
export function summarySentence({ query, data }: Summary): string {
  const dishes = data.dish_count === 1 ? "1 dish" : `${data.dish_count.toLocaleString("en-IN")} dishes`;
  const price = query.maxPrice ? ` at ${rupees(query.maxPrice)} or less` : "";
  const where = query.city ? `in ${query.city}` : "in six cities";
  if (data.dish_count === 0) return `No open restaurant ${where} has a dish you can eat${price}.`;
  const places = data.restaurant_count === 1 ? "1 open restaurant" : `${data.restaurant_count} open restaurants`;
  return `${dishes} you can eat${price}, from ${places} ${where}.`;
}

export function Motivation({ summary, samples }: { summary: Summary | null; samples: boolean }) {
  const reduced = useReducedMotion();
  const count = useCountUp(summary?.data.dish_count ?? 0, reduced);
  if (!summary) return null;
  const sentence = summarySentence(summary);
  const dishes = summary.data.dish_count;
  return (
    <section aria-label="On your menu" className="rounded-field bg-leaf-soft px-3 py-2 text-leaf-deep">
      <p aria-hidden="true">
        {dishes === 0 ? sentence : (
          <>
            <strong className="mr-1 font-display text-2xl tabular-nums">{count.toLocaleString("en-IN")}</strong>
            {dishes === 1 ? "dish " : "dishes "}
            {sentence.slice(sentence.indexOf("you can eat"))}
          </>
        )}
      </p>
      <p role="status" className="sr-only">{sentence}</p>
      {samples && summary.data.samples.length > 0 && (
        <ul aria-label="For example" className="mt-2 space-y-1 border-t border-line pt-2 text-sm">
          {summary.data.samples.map((dish) => (
            <li key={`${dish.name} ${dish.restaurant}`} className="rise flex justify-between gap-3 text-ink">
              <span className="min-w-0">{dish.name} <span className="text-muted">· {dish.restaurant}</span></span>
              <strong>{rupees(dish.price)}</strong>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
