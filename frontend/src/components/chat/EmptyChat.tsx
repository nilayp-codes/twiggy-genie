// What a new chat shows: a past order to repeat, if there is one, and four messages that suit the
// user's city and diet.

import { LeafMark } from "@/components/icons";
import { VegMark } from "@/components/VegMark";
import { suggestions } from "@/lib/suggestions";
import type { Profile, UsualCard } from "@/lib/types";
import { rupees } from "@/lib/words";

/** The whole card is one button. It sends a chat message; the reply is a preview, never an order. */
function PastOrderCard({ card, onPick }: { card: UsualCard; onPick: (text: string) => void }) {
  const { items, restaurant_name, total, message } = card.order;
  return (
    <button type="button" onClick={() => onPick(message)}
      className="card mt-5 block w-full border-leaf px-4 py-3 text-left shadow-raised transition-colors hover:bg-leaf-soft">
      <span className="block text-xs font-bold tracking-wide text-leaf-deep uppercase">
        {card.kind === "usual" ? "Your usual" : "Order again"}
      </span>
      <span className="mt-1 flex items-start gap-3">
        <span className="min-w-0 flex-1">
          {items.map((i) => (
            <span key={i.dish_id} className="block text-lg font-bold break-words">
              <VegMark type={i.veg_type} />
              {i.qty === 1 ? i.name : `${i.qty} × ${i.name}`}
            </span>
          ))}
          <span className="block text-sm break-words text-muted">{restaurant_name}</span>
        </span>
        <span className="shrink-0 text-lg font-bold tabular-nums">{rupees(total)}</span>
      </span>
      <span className="mt-2 block text-sm text-muted">You see a preview first. Nothing is placed until you say yes.</span>
    </button>
  );
}

type Props = {
  profile: Profile | null;
  usual: UsualCard | null | undefined; // undefined: still being read
  onPick: (text: string) => void;
};

export function EmptyChat({ profile, usual, onPick }: Props) {
  return (
    <div className="mx-auto max-w-lg py-6 text-center">
      <LeafMark className="mx-auto size-12" />
      <h2 className="mt-3 text-2xl font-bold text-leaf-deep">What are you in the mood for?</h2>
      <p className="mt-1 text-muted">Ask in your own words, or start with one of these.</p>
      {/* waits for both, so the card does not push the suggestions down as it arrives */}
      {profile && usual !== undefined && (
        <>
          {usual && <PastOrderCard card={usual} onPick={onPick} />}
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
        </>
      )}
    </div>
  );
}
