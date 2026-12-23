"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore } from "react";

import { Field } from "@/components/forms";
import { FormShell, SubmitRow } from "@/components/FormShell";
import { ApiError, api } from "@/lib/api";
import { setToken } from "@/lib/session";
import { useSubmit } from "@/lib/useForm";

const FIELDS = ["email", "password"] as const;
const noSubscription = () => () => undefined;
const wasExpired = () => new URLSearchParams(window.location.search).has("expired");

export function LoginForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, slow, errors, formError, submit } = useSubmit(FIELDS);
  const expired = useSyncExternalStore(noSubscription, wasExpired, () => false);

  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    void submit(async () => {
      // The server answers an empty form with "wrong email or password", which is not the problem.
      const empty = [!email.trim() && "email", !password && "password"].filter(Boolean);
      if (empty.length > 0) {
        const problems = empty.map((field) => ({ field, problem: `enter your ${field}` }));
        throw new ApiError("INVALID_INPUT", "Enter your email and password.", 422, { problems });
      }
      const body = { email, password };
      const { token } = await api<{ token: string }>("/api/auth/login", { method: "POST", body, auth: false });
      setToken(token);
      router.push("/chat");
    });
  }

  return (
    <FormShell title="Log in" intro={<>New here? <Link href="/signup" className="font-bold underline">Create an account</Link> or <Link href="/" className="font-bold underline">try a demo</Link>.</>}>
      {expired && <p className="notice mb-4" role="status">You have been signed out. Log in again, or start a new demo.</p>}
      <form onSubmit={onSubmit} noValidate className="card space-y-4 p-5">
        <Field label="Email" name="email" type="email" autoComplete="email" value={email} error={errors.email}
          onChange={(e) => setEmail(e.target.value)} />
        <Field label="Password" name="password" type="password" autoComplete="current-password" value={password}
          error={errors.password} onChange={(e) => setPassword(e.target.value)} />
        <SubmitRow busy={busy} slow={slow} error={formError} label="Log in" />
      </form>
    </FormShell>
  );
}
