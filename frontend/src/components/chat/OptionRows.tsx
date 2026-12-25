// The dishes Genie offers, as rows that can be tapped. A tap sends "option N", the same message the
// user could type; nothing is ordered without the preview and a yes.

import { ChevronIcon } from "@/components/icons";
import { VegMark } from "@/components/VegMark";
import type { Option } from "@/lib/reply";

const ROW = "flex min-h-11 w-full items-center gap-3 rounded-field border bg-card px-3 py-2 text-left transition-colors";
const ON = "border-edge hover:border-leaf hover:bg-leaf-soft";
const OFF = "cursor-default! border-line";

function Row({ option, active, onPick }: { option: Option; active: boolean; onPick: (text: string) => void }) {
  const { number, name, restaurant, price, minutes, extra, veg } = option;
  return (
    // aria-disabled, not disabled: a row that was just tapped keeps the keyboard focus.
    <button type="button" aria-disabled={!active} tabIndex={active ? 0 : -1} className={`${ROW} ${active ? ON : OFF}`}
      onClick={() => active && onPick(`option ${number}`)}>
      <span aria-hidden="true" className="grid size-6 shrink-0 place-items-center rounded-full bg-leaf-soft text-sm font-bold text-leaf-deep">{number}</span>
      <span className="min-w-0 flex-1">
        <span className="sr-only">Option {number}: </span>
        <span className="block font-bold break-words">
          <VegMark type={veg} />
          {name}
        </span>
        <span className="block text-sm break-words text-muted">{[restaurant, extra].filter(Boolean).join(" · ")}</span>
      </span>
      <span className="shrink-0 text-right">
        <span className="block font-bold tabular-nums">₹{price}</span>
        {minutes && <span className="block text-sm whitespace-nowrap text-muted">{minutes} min</span>}
      </span>
      {/* kept in place when inactive, so the row does not reflow */}
      <ChevronIcon className={`size-4 shrink-0 text-leaf max-sm:hidden ${active ? "" : "invisible"}`} />
    </button>
  );
}

export function OptionRows({ options, active, onPick }: { options: Option[]; active: boolean; onPick: (text: string) => void }) {
  return (
    <ol aria-label="Dishes to choose from" className="space-y-2">
      {options.map((option) => (
        <li key={option.number}><Row option={option} active={active} onPick={onPick} /></li>
      ))}
    </ol>
  );
}
