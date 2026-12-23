// The choices the backend accepts (backend/app/cities.py, allergens.py, schemas.py).

import type { Diet } from "./types";

export const DIETS: { value: Diet; label: string; hint: string }[] = [
  { value: "veg", label: "Veg", hint: "No meat or egg" },
  { value: "jain", label: "Jain", hint: "Jain-friendly dishes only" },
  { value: "eggetarian", label: "Eggetarian", hint: "Veg and egg" },
  { value: "nonveg", label: "Non-veg", hint: "Everything" },
];

export const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"] as const;

export const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"] as const;

export function allergenLabel(tag: string): string {
  return tag.replace(/_/g, " ");
}

/** "Tree nut": the same words, as a button's label. */
export function allergenChip(tag: string): string {
  const words = allergenLabel(tag);
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function dietLabel(diet: string): string {
  return DIETS.find((d) => d.value === diet)?.label ?? diet;
}
