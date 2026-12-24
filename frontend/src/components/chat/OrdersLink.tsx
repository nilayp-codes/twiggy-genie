// Shown under a message that sends the reader to their orders.

import Link from "next/link";

import { mentionsOrders } from "@/lib/words";

export function OrdersLink({ text }: { text: string }) {
  if (!mentionsOrders(text)) return null;
  return (
    <Link href="/orders" className="text-link inline-flex min-h-11 items-center text-sm text-leaf-deep">
      View your orders
    </Link>
  );
}
