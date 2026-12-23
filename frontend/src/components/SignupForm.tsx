"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Field } from "@/components/forms";
import { FormShell, SubmitRow } from "@/components/FormShell";
import { PROFILE_FIELDS, ProfileFields } from "@/components/ProfileFields";
import { api } from "@/lib/api";
import type { ProfileFields as Values } from "@/lib/profileChanges";
import { setToken } from "@/lib/session";
import { useSubmit } from "@/lib/useForm";

const FIELDS = ["email", "password", ...PROFILE_FIELDS];
const START: Values = { name: "", city: "Bengaluru", address: "", diet: "veg", allergens: [], budget: 500 };

export function SignupForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [profile, setProfile] = useState<Values>(START);
  const { busy, slow, errors, formError, submit } = useSubmit(FIELDS);

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    void submit(async () => {
      // An emptied budget box becomes null, which the server reads as its default (500).
      const body = { email, password, ...profile };
      const { token } = await api<{ token: string }>("/api/auth/signup", { method: "POST", body, auth: false });
      setToken(token);
      router.push("/chat");
    });
  }

  return (
    <FormShell title="Create your account" intro={<>Already have one? <Link href="/login" className="font-bold underline">Log in</Link>.</>}>
      <form onSubmit={onSubmit} noValidate className="card space-y-4 p-5">
        <Field label="Email" name="email" type="email" autoComplete="email" value={email} error={errors.email}
          onChange={(e) => setEmail(e.target.value)} />
        <Field label="Password" name="password" type="password" autoComplete="new-password" value={password}
          error={errors.password} hint="At least 8 characters." onChange={(e) => setPassword(e.target.value)} />
        <ProfileFields value={profile} onChange={setProfile} errors={errors} />
        <SubmitRow busy={busy} slow={slow} error={formError} label="Create account" />
      </form>
    </FormShell>
  );
}
