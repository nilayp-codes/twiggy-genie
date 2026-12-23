"use client";

// A native <dialog>: the browser moves focus in, keeps Tab inside, closes on Escape and gives focus
// back to the button that opened it.

import { useEffect, useRef } from "react";

type Props = {
  open: boolean;
  onClose: () => void;
  label: string;
  className: string;
  children: React.ReactNode;
};

export function Modal({ open, onClose, label, className, children }: Props) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    // A click whose target is the dialog itself landed on the dimmed background.
    <dialog ref={ref} className={className} aria-label={label} onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}>
      {children}
    </dialog>
  );
}
