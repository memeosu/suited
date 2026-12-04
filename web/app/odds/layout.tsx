import type { Metadata } from "next";

export const metadata: Metadata = { title: "Odds" };

export default function OddsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
