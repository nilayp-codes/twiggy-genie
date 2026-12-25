// A reply as it is shown on screen: the words cleaned up, split into text and dish options, and cut to
// however far the "typing" has got. Display only: nothing here changes what is stored or sent.

import type { OptionData, VegType } from "./types";
import { inRupees, withoutIds } from "./words";

const ORDER_ID = /\b([0-9a-f]{8})-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi;

export const shortOrderId = (id: string) => `#${id.slice(0, 8).toUpperCase()}`;

export function onScreen(text: string): string {
  return inRupees(withoutIds(text))
    .replace(ORDER_ID, (id) => shortOrderId(id))
    .replace(/\bEval address,/g, "Demo address,"); // demo accounts get this address from the server
}

export type Option = {
  number: number;
  name: string;
  restaurant: string;
  price: string; // as written, digits and commas
  minutes: string; // "" when the server had none
  extra: string; // "rated 4.5 · spice 2/5" or the short reason
  veg?: VegType | null; // only from the server's data
};

export type Block = { kind: "text"; text: string } | { kind: "options"; options: Option[]; lengths: number[] };

// The exact line backend/app/agent/listing.py writes, after ids are gone and "Rs" became "₹":
// "1. Veg Dum Biryani, Sweet Kitchen 36 · ₹286 · 66 min", then "· rated 4.5 · spice 2/5" or " - reason".
const OPTION =
  /^([1-9])\. (.+?) · ₹(\d[\d,]*)(?: · (\d+) min)?((?: · rated \d+(?:\.\d+)?)?(?: · spice [0-5]\/5)?)(?: - (.+))?$/;

function readOption(line: string): Option | null {
  const match = OPTION.exec(line.trim());
  if (!match) return null;
  const [, number, title, price, minutes = "", details = "", reason = ""] = match;
  const comma = title!.indexOf(", ");
  return {
    number: Number(number),
    name: comma < 0 ? title! : title!.slice(0, comma),
    restaurant: comma < 0 ? "" : title!.slice(comma + 2),
    price: price!,
    minutes,
    extra: [details.replace(/^ · /, ""), reason].filter(Boolean).join(" · "),
  };
}

const asRow = (o: OptionData): Option => ({
  number: o.number, name: o.name, restaurant: o.restaurant, price: o.price.toLocaleString("en-IN"),
  minutes: o.eta_min === null ? "" : String(o.eta_min), extra: onScreen(o.extra), veg: o.veg_type,
});

/** The server's data names the line each row replaces. */
function matchOptions(lines: string[], options: OptionData[]): (Option | null)[] {
  const rows = new Map(options.map((o) => [onScreen(o.line).trim(), asRow(o)]));
  return lines.map((line) => rows.get(line.trim()) ?? null);
}

/** For chats saved without that data: lines become rows only when they are numbered 1, 2, ... like the
    server numbers them. */
function readNumbered(lines: string[]): (Option | null)[] {
  const found = lines.map(readOption);
  const numbers = found.flatMap((o) => (o ? [o.number] : []));
  const isList = numbers.length > 1 && numbers.every((n, i) => n === i + 1);
  return isList ? found : lines.map(() => null);
}

/** `text` as it is on screen. Anything that is not an option stays plain text. */
export function parseReply(text: string, options: OptionData[] = []): Block[] {
  const lines = text.split("\n");
  const found = options.length ? matchOptions(lines, options) : readNumbered(lines);
  if (!found.some(Boolean)) return [{ kind: "text", text }];

  const blocks: Block[] = [];
  lines.forEach((line, i) => {
    const option = found[i];
    const last = blocks.at(-1);
    if (option && last?.kind === "options") {
      last.options.push(option);
      last.lengths.push(line.length);
    } else if (option) blocks.push({ kind: "options", options: [option], lengths: [line.length] });
    else if (last?.kind === "text") last.text += `\n${line}`;
    else if (line.trim()) blocks.push({ kind: "text", text: line }); // a blank line between options is dropped
  });
  return blocks;
}

export const hasOptions = (text: string, options: OptionData[] = []) =>
  parseReply(onScreen(text), options).some((b) => b.kind === "options");

const sum = (numbers: number[]) => numbers.reduce((total, n) => total + n, 0);
const sizeOf = (block: Block) => (block.kind === "text" ? block.text.length : sum(block.lengths));

export const replyLength = (blocks: Block[]) => sum(blocks.map(sizeOf));

/** Whole words only, so a word never jumps to the next line half typed. */
function cutText(text: string, count: number): string {
  if (count >= text.length) return text;
  const space = text.slice(count).search(/\s/);
  const cut = text
    .slice(0, space < 0 ? text.length : count + space)
    .replace(/(^|\n)\s*(?:[-*]|\d\.)\s*$/, ""); // no empty bullet
  const bold = cut.split("**").length - 1;
  return bold % 2 ? `${cut}**` : cut; // no stray asterisks while a bold word is being typed
}

/** The first `count` characters of a reply. An option appears as a whole row, never half a row. */
export function reveal(blocks: Block[], count: number): Block[] {
  const out: Block[] = [];
  let left = count;
  for (const block of blocks) {
    if (left <= 0) break;
    if (block.kind === "text") out.push({ kind: "text", text: cutText(block.text, left) });
    else {
      let used = 0;
      const rows = block.lengths.filter((length) => {
        const started = used < left;
        used += length;
        return started;
      }).length;
      out.push({ ...block, options: block.options.slice(0, rows), lengths: block.lengths.slice(0, rows) });
    }
    left -= sizeOf(block);
  }
  return out;
}
