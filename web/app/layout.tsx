import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import Link from "next/link";
import Nav from "@/components/Nav";
import ApiBanner from "@/components/ApiBanner";
import WakeApi from "@/components/WakeApi";

// Apple devices use their system face (SF Pro); everywhere else gets Inter.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

const description =
  "An AI coach for poker decisions, grounded in its own game-theory engine. Play a hand against the computer and ask about any decision, or open a table for up to four friends.";

export const metadata: Metadata = {
  metadataBase: new URL("https://suited-ai.vercel.app"),
  title: { default: "Suited", template: "%s · Suited" },
  description,
  // The preview image is app/opengraph-image.png; Next.js adds its tags.
  openGraph: { title: "Suited", description, siteName: "Suited", type: "website" },
  twitter: { card: "summary_large_image", title: "Suited", description },
};

export const viewport: Viewport = { themeColor: "#0b0b0d", colorScheme: "dark" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        <a href="#main" className="skip-link">Skip to content</a>
        <ApiBanner />
        <WakeApi />
        <Nav />
        <main id="main" className="container">{children}</main>
        <footer className="site">
          <span>A study tool. No real money is involved.</span>
          <Link href="/about">Poker terms explained</Link>
        </footer>
      </body>
    </html>
  );
}
