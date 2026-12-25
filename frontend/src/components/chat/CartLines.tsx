"use client";

// The cart's lines with minus, quantity, plus and remove. A tap changes the number at once; the writer
// (cartWriter.ts) sends it. A removed line stays in its place with Undo.

import { useState } from "react";

import { Dots } from "@/components/chat/Trace";
import { MinusIcon, PlusIcon, TrashIcon } from "@/components/icons";
import { VegMark } from "@/components/VegMark";
import type { CartChanges } from "@/lib/cartChanges";
import { cartLines, MAX_QTY, type CartWriter, type CartWrites, type Line } from "@/lib/cartWriter";
import type { Cart } from "@/lib/types";
import { rupees } from "@/lib/words";

// aria-disabled, not disabled: a button that just reached its limit keeps the keyboard's place.
const ROUND = "grid size-11 shrink-0 place-items-center rounded-full text-leaf-deep transition-colors hover:bg-leaf-soft aria-disabled:cursor-default aria-disabled:opacity-40 aria-disabled:hover:bg-transparent";

type Focus = { dishId: string; on: "undo" | "more" } | null;

type RowProps = {
  line: Line;
  busy: boolean; // a chat turn is running
  flash: number; // above 0: the server's amount just changed
  focus: (on: "undo" | "more") => ((el: HTMLButtonElement | null) => void) | undefined;
  onQty: (qty: number) => void;
  onStep: (by: 1 | -1) => void;
};

function RemovedRow({ line, busy, focus, onQty }: RowProps) {
  const { item } = line;
  return (
    <div className="flex items-center gap-2">
      <p className="min-w-0 flex-1 text-sm break-words text-muted">Removed {item.name}</p>
      <button type="button" ref={focus("undo")} aria-disabled={busy} aria-label={`Undo removing ${item.name}`}
        className="btn-secondary shrink-0 px-4 text-sm aria-disabled:opacity-40" onClick={() => !busy && onQty(item.qty)}>
        Undo
      </button>
    </div>
  );
}

function ItemRow({ line, busy, flash, focus, onQty, onStep }: RowProps) {
  const { item, qty, saving } = line;
  const least = busy || qty <= 1;
  const most = busy || qty >= MAX_QTY;
  return (
    <>
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 break-words">
          <VegMark type={item.veg_type} />
          {item.name}
        </p>
        {/* the server's amount: muted while a new number is on its way */}
        <span key={flash} className={`shrink-0 tabular-nums ${saving ? "text-muted" : ""} ${flash ? "flash" : ""}`}>{rupees(item.line_total)}</span>
      </div>
      <div className="mt-1 flex items-center gap-2">
        <div role="group" aria-label={`Quantity of ${item.name}`} className="flex items-center rounded-full border border-edge bg-card">
          <button type="button" className={ROUND} aria-disabled={least} aria-label={`One less ${item.name}`}
            onClick={() => !least && onStep(-1)}><MinusIcon className="size-4" /></button>
          <output className="min-w-8 text-center font-bold tabular-nums">{qty}</output>
          <button type="button" ref={focus("more")} className={ROUND} aria-disabled={most} aria-label={`One more ${item.name}`}
            onClick={() => !most && onStep(1)}><PlusIcon className="size-4" /></button>
        </div>
        <span className="flex flex-1 items-center gap-2 text-xs text-muted">
          {saving && <><Dots /><span className="sr-only">Saving</span></>}
          {qty >= MAX_QTY && <span>Most: {MAX_QTY}</span>}
        </span>
        <button type="button" className={ROUND} aria-disabled={busy} aria-label={`Remove ${item.name}`}
          onClick={() => !busy && onQty(0)}><TrashIcon /></button>
      </div>
    </>
  );
}

type Props = { cart: Cart; writer: CartWriter; writes: CartWrites; busy: boolean; changes: CartChanges };

export function CartLines({ cart, writer, writes, busy, changes }: Props) {
  // Per copy of the panel (side column and phone sheet): the one that was used gets the focus.
  const [focused, setFocused] = useState<Focus>(null);
  return (
    <ul aria-label="Dishes in your cart" className="divide-y divide-line">
      {cartLines(cart, writes).map((line) => {
        const id = line.item.dish_id;
        const change = (qty: number) => {
          if (qty === 0) setFocused({ dishId: id, on: "undo" });
          else if (line.removed) setFocused({ dishId: id, on: "more" });
          writer.change({ ...line.item, qty: line.qty }, line.at, qty);
        };
        // Counted from the number on its way, not the one last drawn: two taps can land before a redraw.
        const step = (by: 1 | -1) => change(Math.max(1, (writer.snapshot().target.get(id) ?? line.qty) + by));
        const focus = (on: "undo" | "more") =>
          focused?.dishId === id && focused.on === on
            ? (el: HTMLButtonElement | null) => {
                if (!el) return;
                el.focus();
                setFocused(null);
              }
            : undefined;
        const Row = line.removed ? RemovedRow : ItemRow;
        return (
          <li key={id} aria-busy={line.saving || undefined} className="py-2 first:pt-0">
            <Row line={line} busy={busy} flash={changes.lines.has(id) ? changes.version : 0} focus={focus} onQty={change} onStep={step} />
            {line.error && <p role="alert" className="error-text">{line.error}</p>}
          </li>
        );
      })}
    </ul>
  );
}
