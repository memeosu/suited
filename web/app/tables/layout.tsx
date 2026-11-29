import type { Metadata } from "next";
import QueryProvider from "@/components/play/QueryProvider";
import TelegramScript from "@/components/tables/TelegramScript";

export const metadata: Metadata = { title: "Play friends" };

export default function TablesLayout({ children }: { children: React.ReactNode }) {
  return (
    <QueryProvider>
      <TelegramScript />
      {children}
    </QueryProvider>
  );
}
