"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { AllergenPicker, CitySelect, DietPicker } from "@/components/forms";
import { ApiError, api } from "@/lib/api";
import { useSlow } from "@/lib/hooks";
import { setToken } from "@/lib/session";
import type { Diet } from "@/lib/types";

/** A fresh account with the chosen profile, straight into the chat: no email, no password. */
export function DemoBox() {
  const router = useRouter();
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [city, setCity] = useState("Bengaluru");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const slow = useSlow(busy);

  async function start(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = { diet, allergens, city, budget: 500 };
      const { token } = await api<{ token: string }>("/api/eval/token", { method: "POST", body, auth: false });
      setToken(token);
      router.push("/chat");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not start the demo. Please try again.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={start} className="card flex flex-col gap-3 p-4 shadow-raised sm:gap-4 sm:p-5" aria-labelledby="demo-title">
      <div>
        <h2 id="demo-title" className="text-xl font-bold sm:text-2xl">Try it now</h2>
        <p className="text-sm text-muted max-sm:sr-only">A throwaway account with the profile you pick. No email needed.</p>
      </div>
      <DietPicker value={diet} onChange={setDiet} />
      <AllergenPicker value={allergens} onChange={setAllergens} />
      <CitySelect value={city} onChange={setCity} />
      <button type="submit" className="btn-primary w-full text-lg" disabled={busy}>
        {busy ? "Setting your table…" : "Try a demo"}
      </button>
      <p role="status" className="text-center text-sm text-muted empty:hidden">
        {slow ? "Waking up the kitchen… the free server can take up to a minute." : ""}
      </p>
      {error && <p role="alert" className="error-text text-center">{error}</p>}
    </form>
  );
}
