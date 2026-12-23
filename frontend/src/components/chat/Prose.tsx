// A reply as plain text with a little layout: paragraphs, "- " lists and **bold**. Everything goes
// through React as text, so nothing in a reply (or in a dish name) can become HTML.

import { inRupees, withoutIds } from "@/lib/words";

const BULLET = /^\s*[-*]\s+/;

function bold(text: string): React.ReactNode[] {
  // With a capturing group, split() puts the bold parts at the odd positions.
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}

/** Runs of bullet lines become one list; other lines stay together as a paragraph. */
function blocks(text: string): { list: boolean; lines: string[] }[] {
  const out: { list: boolean; lines: string[] }[] = [];
  let open = false;
  for (const line of text.split("\n")) {
    if (!line.trim()) {
      open = false;
      continue;
    }
    const list = BULLET.test(line);
    const last = out.at(-1);
    const value = list ? line.replace(BULLET, "") : line;
    if (open && last && last.list === list) last.lines.push(value);
    else out.push({ list, lines: [value] });
    open = true;
  }
  return out;
}

export function Prose({ text }: { text: string }) {
  return (
    <div className="space-y-2 break-words">
      {blocks(inRupees(withoutIds(text))).map((block, i) =>
        block.list ? (
          <ul key={i} className="list-disc space-y-1 pl-5">
            {block.lines.map((line, j) => <li key={j}>{bold(line)}</li>)}
          </ul>
        ) : (
          <p key={i} className="whitespace-pre-line">{bold(block.lines.join("\n"))}</p>
        ),
      )}
    </div>
  );
}
