"use client";

// The form pieces shared by the demo box, signup, login and profile.

import { ALLERGENS, CITIES, DIETS, allergenChip } from "@/lib/options";
import type { Diet } from "@/lib/types";

export type Errors = Record<string, string>;

type FieldProps = React.InputHTMLAttributes<HTMLInputElement> & { label: string; name: string; error?: string; hint?: string };

export function Field({ label, name, error, hint, ...input }: FieldProps) {
  return (
    <div>
      <label className="label" htmlFor={name}>{label}</label>
      <input id={name} name={name} className="field" aria-invalid={Boolean(error)}
        aria-describedby={error ? `${name}-error` : hint ? `${name}-hint` : undefined} {...input} />
      {hint && !error && <p id={`${name}-hint`} className="mt-1 text-sm text-muted">{hint}</p>}
      <FieldError name={name} error={error} />
    </div>
  );
}

export function FieldError({ name, error }: { name: string; error?: string }) {
  if (!error) return null;
  return <p id={`${name}-error`} className="error-text" role="alert">{error}</p>;
}

export function CitySelect({ value, onChange, error }: { value: string; onChange: (city: string) => void; error?: string }) {
  return (
    <div>
      <label className="label" htmlFor="city">City</label>
      <select id="city" className="field" value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={Boolean(error)}
        aria-describedby={error ? "city-error" : undefined}>
        {CITIES.map((city) => <option key={city}>{city}</option>)}
      </select>
      <FieldError name="city" error={error} />
    </div>
  );
}

export function DietPicker({ value, onChange, error }: { value: Diet; onChange: (diet: Diet) => void; error?: string }) {
  return (
    <fieldset>
      <legend className="label">Diet</legend>
      <div className="flex flex-wrap gap-2">
        {DIETS.map((diet) => (
          <label key={diet.value} className="chip" title={diet.hint}>
            <input type="radio" name="diet" className="sr-only" checked={value === diet.value} onChange={() => onChange(diet.value)} />
            {diet.label}
          </label>
        ))}
      </div>
      <FieldError name="diet" error={error} />
    </fieldset>
  );
}

export function AllergenPicker({ value, onChange, error }: { value: string[]; onChange: (list: string[]) => void; error?: string }) {
  // Allergens saved through the API that are not in our list are still shown, so they are not lost.
  const options = [...ALLERGENS, ...value.filter((a) => !(ALLERGENS as readonly string[]).includes(a))];
  const toggle = (tag: string) => onChange(value.includes(tag) ? value.filter((a) => a !== tag) : [...value, tag]);
  return (
    <fieldset>
      <legend className="label">Allergies <span className="font-normal text-muted">(tap any that apply)</span></legend>
      <div className="flex flex-wrap gap-2">
        {options.map((tag) => (
          <label key={tag} className="chip">
            <input type="checkbox" name="allergens" className="sr-only" checked={value.includes(tag)} onChange={() => toggle(tag)} />
            {allergenChip(tag)}
          </label>
        ))}
      </div>
      <FieldError name="allergens" error={error} />
    </fieldset>
  );
}
