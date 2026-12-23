// The signup steps as data: which step holds which field, and what to ask the catalog at each step.

import type { ProfileFields } from "./profileChanges";

export type SignupValues = ProfileFields & { email: string; password: string };

export const STEPS = [
  { title: "Your food", fields: ["diet", "allergens"] },
  { title: "Your place", fields: ["city", "address"] },
  { title: "Your budget", fields: ["name", "budget"] },
  { title: "Save it", fields: ["email", "password"] },
] as const;

export const SIGNUP_FIELDS: string[] = STEPS.flatMap((step) => [...step.fields]);

export const stepOfField = (field: string) => STEPS.findIndex((step) => (step.fields as readonly string[]).includes(field));

/** Where to go for a server error: the earliest step that holds one of the fields, and that field. */
export function firstProblem(fields: string[]): { step: number; field: string } | null {
  const found = fields.map((field) => ({ step: stepOfField(field), field })).filter((p) => p.step >= 0);
  return found.sort((a, b) => a.step - b.step)[0] ?? null;
}

export type SummaryQuery = { diet: string; allergens: string[]; city?: string; maxPrice?: number };

const MAX_PRICE = 100_000; // the server refuses more

/** Only what has been asked for so far narrows the count: the city from step 2, the budget from step 3. */
export function summaryQuery(values: ProfileFields, step: number): SummaryQuery {
  const budget = Math.floor(values.budget); // NaN while the box is empty
  return {
    diet: values.diet,
    allergens: [...values.allergens].sort(),
    city: step >= 1 ? values.city : undefined,
    maxPrice: step >= 2 && budget >= 1 ? Math.min(budget, MAX_PRICE) : undefined,
  };
}

export function summaryPath({ diet, allergens, city, maxPrice }: SummaryQuery): string {
  const params = new URLSearchParams({ diet });
  if (allergens.length) params.set("allergens", allergens.join(","));
  if (city) params.set("city", city);
  if (maxPrice) params.set("max_price", String(maxPrice));
  return `/api/catalog/summary?${params}`;
}
