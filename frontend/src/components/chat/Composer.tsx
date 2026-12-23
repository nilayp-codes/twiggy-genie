"use client";

import Link from "next/link";

import { SendIcon } from "@/components/icons";
import { allergenLabel, dietLabel } from "@/lib/options";
import type { Profile } from "@/lib/types";

type Props = {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  busy: boolean;
  profile: Profile | null;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
};

/** The diet and allergies Genie is working with, one tap from changing them. */
function ActiveProfile({ profile }: { profile: Profile }) {
  const allergies = profile.allergens.length
    ? `no ${profile.allergens.map(allergenLabel).join(", no ")}`
    : "no allergies";
  return (
    <Link href="/profile" className="mb-2 inline-flex min-h-11 flex-wrap items-center gap-x-2 rounded-field border border-line bg-card px-3 py-1 text-sm hover:bg-leaf-soft">
      <strong className="text-leaf-deep">{dietLabel(profile.diet)}</strong>
      <span>{allergies}</span>
      <span className="text-muted">{profile.city}</span>
      <span className="text-link">Edit</span>
    </Link>
  );
}

export function Composer({ value, onChange, onSend, busy, profile, inputRef }: Props) {
  function onKeyDown(event: React.KeyboardEvent) {
    // Enter sends, Shift+Enter is a new line. isComposing: an input method is still building a word.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    onSend();
  }

  return (
    <div>
      {profile && <ActiveProfile profile={profile} />}
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); onSend(); }}>
        <label htmlFor="message" className="sr-only">Message to Genie</label>
        <textarea id="message" ref={inputRef} rows={1} maxLength={1000} value={value}
          onChange={(e) => onChange(e.target.value)} onKeyDown={onKeyDown}
          placeholder="What are you craving?"
          className="field field-sizing-content max-h-32 flex-1 resize-none" />
        <button type="submit" className="btn-primary shrink-0 px-3" aria-label="Send" disabled={busy || !value.trim()}>
          <SendIcon />
        </button>
      </form>
      <p className="mt-1 text-xs text-muted">Genie is an AI assistant. Check the preview before you say yes.</p>
    </div>
  );
}
