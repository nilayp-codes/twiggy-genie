"use client";

// The profile fields, used by the signup steps and the profile form.

import { AllergenPicker, CitySelect, DietPicker, Field, type Errors } from "@/components/forms";
import type { ProfileFields as Values } from "@/lib/profileChanges";

export const PROFILE_FIELDS = ["name", "city", "address", "diet", "allergens", "budget"] as const;

type One<T> = { value: T; onChange: (value: T) => void; error?: string };

export function NameField({ value, onChange, error }: One<string>) {
  return (
    <Field label="Name" name="name" autoComplete="name" value={value} error={error}
      onChange={(e) => onChange(e.target.value)} />
  );
}

export function AddressField({ value, onChange, error }: One<string>) {
  return (
    <Field label="Delivery address" name="address" autoComplete="street-address" value={value}
      error={error} hint="Orders only ever go to this address. Empty means the city centre."
      onChange={(e) => onChange(e.target.value)} />
  );
}

/** An emptied box is NaN, which is sent as null. */
export function BudgetField({ value, onChange, error }: One<number>) {
  return (
    <Field label="Usual budget (₹)" name="budget" type="number" inputMode="numeric" min={1}
      value={Number.isNaN(value) ? "" : value} error={error} hint="Genie warns you when an order goes over it."
      onChange={(e) => onChange(e.target.value === "" ? Number.NaN : Number(e.target.value))} />
  );
}

type Props = { value: Values; onChange: (value: Values) => void; errors: Errors };

export function ProfileFields({ value, onChange, errors }: Props) {
  const set = <K extends keyof Values>(key: K, next: Values[K]) => onChange({ ...value, [key]: next });
  return (
    <>
      <NameField value={value.name} onChange={(name) => set("name", name)} error={errors.name} />
      <DietPicker value={value.diet} onChange={(diet) => set("diet", diet)} error={errors.diet} />
      <AllergenPicker value={value.allergens} onChange={(list) => set("allergens", list)} error={errors.allergens} />
      <CitySelect value={value.city} onChange={(city) => set("city", city)} error={errors.city} />
      <AddressField value={value.address} onChange={(address) => set("address", address)} error={errors.address} />
      <BudgetField value={value.budget} onChange={(budget) => set("budget", budget)} error={errors.budget} />
    </>
  );
}
