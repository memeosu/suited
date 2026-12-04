"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { BrandMark } from "@/components/table/Avatar";

// Each entry lists the paths it covers: Play holds the home hub and both ways to play,
// Hand charts both charts.
const LINKS = [
  ["/", "Play", ["/play", "/tables"]],
  ["/coach", "Coach", []],
  ["/odds", "Odds", []],
  ["/ranges", "Hand charts", ["/pushfold"]],
] as const;

const covers = (path: string, href: string, also: readonly string[]) =>
  path === href || also.some((p) => path === p || path.startsWith(`${p}/`));

export default function Nav() {
  const path = usePathname();
  return (
    <nav className="site" aria-label="Main">
      <div className="inner">
        <Link href="/" className="brand">
          <BrandMark />
          <span>Poker Odds Lab</span>
        </Link>
        <div className="links">
          {LINKS.map(([href, label, also]) => (
            <Link key={href} href={href} className="link" aria-current={covers(path, href, also) ? "page" : undefined}>
              {label}
            </Link>
          ))}
        </div>
      </div>
    </nav>
  );
}
