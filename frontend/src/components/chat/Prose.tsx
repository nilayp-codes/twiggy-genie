// A reply as plain text with a little layout: paragraphs, "- " lists, **bold** and dish options.
// Everything goes through React as text, so nothing in a reply (or in a dish name) can become HTML.

import { OptionRows } from "@/components/chat/OptionRows";
import type { Block } from "@/lib/reply";

const BULLET = /^\s*[-*]\s+/;

function bold(text: string): React.ReactNode[] {
  // With a capturing group, split() puts the bold parts at the odd positions.
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}

/** Runs of bullet lines become one list; other lines stay together as a paragraph. */
function paragraphs(text: string): { list: boolean; lines: string[] }[] {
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

/** `caret` puts the typing cursor after the last word. */
function Words({ text, caret }: { text: string; caret: boolean }) {
  const parts = paragraphs(text);
  const cursor = <span className="caret" aria-hidden="true" />;
  return parts.map((part, i) => {
    const end = caret && i === parts.length - 1;
    return part.list ? (
      <ul key={i} className="list-disc space-y-1 pl-5">
        {part.lines.map((line, j) => <li key={j}>{bold(line)}{end && j === part.lines.length - 1 && cursor}</li>)}
      </ul>
    ) : (
      <p key={i} className="whitespace-pre-line">{bold(part.lines.join("\n"))}{end && cursor}</p>
    );
  });
}

type Props = { blocks: Block[]; caret?: boolean; active?: boolean; onPick?: (text: string) => void };

export function Prose({ blocks, caret = false, active = false, onPick = () => undefined }: Props) {
  return (
    <div className="space-y-2 break-words">
      {blocks.map((block, i) =>
        block.kind === "options" ? (
          <OptionRows key={i} options={block.options} active={active} onPick={onPick} />
        ) : (
          <Words key={i} text={block.text} caret={caret && i === blocks.length - 1} />
        ),
      )}
    </div>
  );
}
