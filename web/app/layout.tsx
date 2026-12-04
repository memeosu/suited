import type { Metadata } from "next";
import { Geist, Instrument_Serif } from "next/font/google";
import "./globals.css";
import Link from "next/link";
import Nav from "@/components/Nav";
import ApiBanner from "@/components/ApiBanner";

const geist = Geist({ subsets: ["latin"], variable: "--font-geist", display: "swap" });
const instrument = Instrument_Serif({ subsets: ["latin"], weight: "400", variable: "--font-instrument", display: "swap" });

export const metadata: Metadata = {
  title: "Poker Odds Lab",
  description: "Pick two hands and see each player's chances of winning. Includes hand charts, short-stack strategy and play-money games.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${geist.variable} ${instrument.variable}`}>
      <body>
        <a href="#main" className="sr-only">Skip to content</a>
        <ApiBanner />
        <Nav />
        <main id="main" className="container">{children}</main>
        <footer className="site">
          For learning and analysis. No real money involved. <Link href="/about">Poker terms explained</Link>
        </footer>
      </body>
    </html>
  );
}
