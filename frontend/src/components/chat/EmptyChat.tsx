// What a new chat shows: a greeting and four messages that suit the user's city and diet.

import { LeafMark } from "@/components/icons";
import { suggestions } from "@/lib/suggestions";
import type { Profile } from "@/lib/types";

export function EmptyChat({ profile, onPick }: { profile: Profile | null; onPick: (text: string) => void }) {
  return (
    <div className="mx-auto max-w-lg py-6 text-center">
      <LeafMark className="mx-auto size-12" />
      <h2 className="mt-3 text-2xl font-bold text-leaf-deep">What are you in the mood for?</h2>
      <p className="mt-1 text-muted">Ask in your own words, or start with one of these.</p>
      {profile && (
        <ul className="mt-5 grid gap-2 sm:grid-cols-2">
          {suggestions(profile.city, profile.diet).map((text) => (
            <li key={text}>
              <button type="button" onClick={() => onPick(text)}
                className="card h-full min-h-11 w-full px-4 py-3 text-left transition-colors hover:border-leaf hover:bg-leaf-soft">
                {text}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
