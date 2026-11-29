"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  ["/", "Odds"],
  ["/play", "Play"],
  ["/tables", "Play friends"],
  ["/ranges", "Hand charts"],
  ["/pushfold", "All-in or fold"],
  ["/solvers", "Poker AI"],
  ["/about", "Learn"],
] as const;

export default function Nav() {
  const path = usePathname();
  return (
    <nav className="site" aria-label="Main">
      <div className="inner">
        <Link href="/" className="brand">Poker Odds Lab</Link>
        <div className="links">
          {LINKS.map(([href, label]) => (
            <Link key={href} href={href} className="link" aria-current={path === href || (href !== "/" && path.startsWith(`${href}/`)) ? "page" : undefined}>
              {label}
            </Link>
          ))}
        </div>
      </div>
    </nav>
  );
}
