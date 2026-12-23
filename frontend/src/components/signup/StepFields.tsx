"use client";

import { AllergenPicker, CitySelect, DietPicker, Field, type Errors } from "@/components/forms";
import { AddressField, BudgetField, NameField } from "@/components/ProfileFields";
import type { SignupValues } from "@/lib/signup";

type Props = { step: number; value: SignupValues; onChange: (value: SignupValues) => void; errors: Errors };

export function StepFields({ step, value, onChange, errors }: Props) {
  const set = <K extends keyof SignupValues>(key: K, next: SignupValues[K]) => onChange({ ...value, [key]: next });
  if (step === 0) {
    return (
      <>
        <DietPicker value={value.diet} onChange={(diet) => set("diet", diet)} error={errors.diet} />
        <AllergenPicker value={value.allergens} onChange={(list) => set("allergens", list)} error={errors.allergens} />
      </>
    );
  }
  if (step === 1) {
    return (
      <>
        <CitySelect value={value.city} onChange={(city) => set("city", city)} error={errors.city} />
        <AddressField value={value.address} onChange={(address) => set("address", address)} error={errors.address} />
      </>
    );
  }
  if (step === 2) {
    return (
      <>
        <NameField value={value.name} onChange={(name) => set("name", name)} error={errors.name} />
        <BudgetField value={value.budget} onChange={(budget) => set("budget", budget)} error={errors.budget} />
      </>
    );
  }
  return (
    <>
      <Field label="Email" name="email" type="email" autoComplete="email" value={value.email} error={errors.email}
        onChange={(e) => set("email", e.target.value)} />
      <Field label="Password" name="password" type="password" autoComplete="new-password" value={value.password}
        error={errors.password} hint="At least 8 characters." onChange={(e) => set("password", e.target.value)} />
    </>
  );
}
