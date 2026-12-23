"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { FormShell, SubmitRow } from "@/components/FormShell";
import { PROFILE_FIELDS, ProfileFields } from "@/components/ProfileFields";
import { api } from "@/lib/api";
import { useSignedIn, useSlow } from "@/lib/hooks";
import { changedFields } from "@/lib/profileChanges";
import { onScreen } from "@/lib/reply";
import type { Profile, ProfileUpdateResult } from "@/lib/types";
import { useSubmit } from "@/lib/useForm";

const DEMO_EMAIL = /@eval\.twiggy\.invalid$/;

/** A demo account's address as it is shown. Unchanged fields are not sent, so nothing stored changes. */
const forScreen = <T extends Profile>(profile: T): T => ({ ...profile, address: onScreen(profile.address) });

function ProfileForm({ initial }: { initial: Profile }) {
  const [saved, setSaved] = useState(() => forScreen(initial));
  const [values, setValues] = useState(saved);
  const [result, setResult] = useState<ProfileUpdateResult | null>(null);
  const { busy, slow, errors, formError, submit } = useSubmit(PROFILE_FIELDS);

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setResult(null);
    void submit(async () => {
      const body = changedFields(saved, values);
      const next = forScreen(await api<ProfileUpdateResult>("/api/profile", { method: "PUT", body }));
      setSaved(next);
      setValues(next);
      setResult(next);
    });
  }

  return (
    <form onSubmit={onSubmit} noValidate className="card space-y-4 p-5">
      <ProfileFields value={values} onChange={(next) => setValues({ ...values, ...next })} errors={errors} />
      {result && (
        <div role="status" className="notice">
          <p className="font-bold">Saved.</p>
          {result.removed_from_cart.length > 0 && (
            <p>Taken out of your cart because of this change: {result.removed_from_cart.join(", ")}.</p>
          )}
          <p><Link href="/chat" className="inline-flex min-h-11 items-center font-bold underline">Back to the chat</Link></p>
        </div>
      )}
      <SubmitRow busy={busy} slow={slow} error={formError} label="Save changes" />
    </form>
  );
}

export function ProfileScreen() {
  const ready = useSignedIn();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  const slow = useSlow(ready && !profile && !error);

  useEffect(() => {
    if (!ready) return;
    api<Profile>("/api/profile").then(setProfile).catch((e: Error) => setError(e.message));
  }, [ready]);

  const who = !profile ? "" : DEMO_EMAIL.test(profile.email) ? "Demo account" : profile.email;
  return (
    <FormShell title="Your profile" intro={who || "Genie uses this for every search and order."}>
      {error && <p role="alert" className="error-text">{error}</p>}
      {!profile && !error && <p role="status">{slow ? "Waking up the kitchen…" : "Loading…"}</p>}
      {profile && <ProfileForm initial={profile} />}
    </FormShell>
  );
}
