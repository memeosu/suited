import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import Link from "next/link";
import Nav from "@/components/Nav";
import ApiBanner from "@/components/ApiBanner";

// Apple devices use their system face (SF Pro); everywhere else gets Inter.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Poker Odds Lab", template: "%s · Poker Odds Lab" },
  description:
    "Play-money Texas Hold'em with up to three friends or against the computer, with an odds calculator and hand charts built on the same engine.",
};

export const viewport: Viewport = { themeColor: "#0b0b0d", colorScheme: "dark" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        <a href="#main" className="skip-link">Skip to content</a>
        <ApiBanner />
        <Nav />
        <main id="main" className="container">{children}</main>
        <footer className="site">
          <span>Play chips only. They cannot be bought, cashed out or exchanged.</span>
          <Link href="/about">Poker terms explained</Link>
        </footer>
      </body>
    </html>
  );
}
