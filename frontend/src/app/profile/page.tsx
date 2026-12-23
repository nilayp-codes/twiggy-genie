import type { Metadata } from "next";

import { ProfileScreen } from "@/components/ProfileScreen";

export const metadata: Metadata = { title: "Your profile" };

export default function Page() {
  return <ProfileScreen />;
}
