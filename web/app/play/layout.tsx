import type { Metadata } from "next";
import QueryProvider from "@/components/play/QueryProvider";

export const metadata: Metadata = { title: "Play" };

export default function PlayLayout({ children }: { children: React.ReactNode }) {
  return <QueryProvider>{children}</QueryProvider>;
}
