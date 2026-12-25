// Hand-drawn inline icons (no icon library, no emoji). All are decorative: the text beside them, or
// the button's aria-label, says what they mean.

type Props = { className?: string };

function Icon({ className = "size-5", children }: Props & { children: React.ReactNode }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true" className={className}>
      {children}
    </svg>
  );
}

/** A curry leaf on its stem: the app's mark. */
export function LeafMark({ className = "size-8" }: Props) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={className}>
      <rect width="32" height="32" rx="9" fill="var(--color-leaf)" />
      <path d="M8 24C10 16 16 9 25 7c0 9-5 16-14 16" fill="var(--color-leaf-soft)" />
      <path d="M7 26c4-6 9-11 15-15" stroke="var(--color-turmeric)" strokeWidth="2.4" fill="none" strokeLinecap="round" />
    </svg>
  );
}

export const SendIcon = (p: Props) => <Icon {...p}><path d="M5 12h13M12 5l7 7-7 7" /></Icon>;
export const CheckIcon = (p: Props) => <Icon {...p}><path d="M5 12.5l4.5 4.5L19 7" /></Icon>;
export const CrossIcon = (p: Props) => <Icon {...p}><path d="M6 6l12 12M18 6L6 18" /></Icon>;
/** The tick of a placed order. pathLength 1 lets CSS draw it (globals.css, .draw). */
export const PlacedTick = ({ className }: Props) => <Icon className={className}><path pathLength={1} d="M5 12.5l4.5 4.5L19 7" /></Icon>;
export const PlusIcon = (p: Props) => <Icon {...p}><path d="M12 5v14M5 12h14" /></Icon>;
export const MinusIcon = (p: Props) => <Icon {...p}><path d="M5 12h14" /></Icon>;
export const TrashIcon = (p: Props) => <Icon {...p}><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5" /></Icon>;
export const ChatsIcon = (p: Props) => <Icon {...p}><path d="M4 6h16M4 12h16M4 18h10" /></Icon>;
export const ChevronIcon = (p: Props) => <Icon {...p}><path d="M9 6l6 6-6 6" /></Icon>;
export const BagIcon = (p: Props) => <Icon {...p}><path d="M6 8h12l-1 12H7L6 8zM9 8V6a3 3 0 016 0v2" /></Icon>;
