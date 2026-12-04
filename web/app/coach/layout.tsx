import type { Metadata } from "next";
import QueryProvider from "@/components/play/QueryProvider";

export const metadata: Metadata = {
  title: "Hand coach",
  description:
    "Ask about any hand you play against the computer. The coach runs the app's equity engine for every number and cites the article behind each rule.",
};

export default function CoachLayout({ children }: { children: React.ReactNode }) {
  return <QueryProvider>{children}</QueryProvider>;
}
