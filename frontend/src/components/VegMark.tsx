// The mark on Indian food packets: a green square with a dot (veg), a brown-red one with a triangle
// (non-veg), and for egg a square with an egg in it. The shape differs as well as the colour, and the
// word is there for screen readers. Nothing is drawn for a dish saved before the server sent the type.

import type { VegType } from "@/lib/types";

const MARKS: Record<VegType, { label: string; frame: string; shape: React.ReactNode }> = {
  veg: { label: "Veg", frame: "text-leaf", shape: <circle cx="8" cy="8" r="3.5" className="fill-current" /> },
  nonveg: { label: "Non-veg", frame: "text-chili", shape: <path d="M8 4l4.2 7.4H3.8z" className="fill-current" /> },
  egg: {
    label: "Contains egg",
    frame: "text-edge",
    shape: <ellipse cx="8" cy="8.2" rx="3" ry="4" className="fill-turmeric stroke-current" strokeWidth="1.2" />,
  },
};

export function VegMark({ type }: { type?: VegType | null }) {
  const mark = type ? MARKS[type] : undefined;
  if (!mark) return null;
  return (
    // relative: the sr-only word is positioned, and must stay inside the line it belongs to
    <span className="relative mr-1.5 inline-block align-middle" title={mark.label}>
      <svg viewBox="0 0 16 16" aria-hidden="true" className={`size-4 ${mark.frame}`}>
        <rect x="1" y="1" width="14" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="1.8" />
        {mark.shape}
      </svg>
      <span className="sr-only">{mark.label}: </span>
    </span>
  );
}
