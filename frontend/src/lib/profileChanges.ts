// PUT /api/profile changes only the fields it is sent. Sending an unchanged address together with a
// new city would pin the old city's address, so only real changes are sent.

import type { Profile } from "./types";

export type ProfileFields = Omit<Profile, "email">;

export function changedFields(before: ProfileFields, after: ProfileFields): Partial<ProfileFields> {
  const changes: Record<string, unknown> = {};
  for (const key of ["name", "city", "address", "diet", "budget"] as const) {
    if (before[key] !== after[key]) changes[key] = after[key];
  }
  const sorted = (list: string[]) => [...list].sort().join(",");
  if (sorted(before.allergens) !== sorted(after.allergens)) changes.allergens = after.allergens;
  return changes as Partial<ProfileFields>;
}
