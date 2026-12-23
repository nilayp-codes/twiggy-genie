"use client";

// The profile part of the signup and profile forms.

import { AllergenPicker, CitySelect, DietPicker, Field, type Errors } from "@/components/forms";
import type { ProfileFields as Values } from "@/lib/profileChanges";

export const PROFILE_FIELDS = ["name", "city", "address", "diet", "allergens", "budget"] as const;

type Props = { value: Values; onChange: (value: Values) => void; errors: Errors };

export function ProfileFields({ value, onChange, errors }: Props) {
  const set = <K extends keyof Values>(key: K, next: Values[K]) => onChange({ ...value, [key]: next });
  return (
    <>
      <Field label="Name" name="name" autoComplete="name" value={value.name} error={errors.name}
        onChange={(e) => set("name", e.target.value)} />
      <DietPicker value={value.diet} onChange={(diet) => set("diet", diet)} error={errors.diet} />
      <AllergenPicker value={value.allergens} onChange={(list) => set("allergens", list)} error={errors.allergens} />
      <CitySelect value={value.city} onChange={(city) => set("city", city)} error={errors.city} />
      <Field label="Delivery address" name="address" autoComplete="street-address" value={value.address}
        error={errors.address} hint="Orders only ever go to this address. Empty means the city centre."
        onChange={(e) => set("address", e.target.value)} />
      <Field label="Usual budget (₹)" name="budget" type="number" inputMode="numeric" min={1}
        value={Number.isNaN(value.budget) ? "" : value.budget} error={errors.budget}
        hint="Genie warns you when an order goes over it."
        onChange={(e) => set("budget", e.target.value === "" ? Number.NaN : Number(e.target.value))} />
    </>
  );
}
