import Link from "next/link";

type Tab = { href: string; label: string };

/** Switches between two pages that share one entry in the main nav. */
export default function SubNav({ label, tabs, current }: { label: string; tabs: Tab[]; current: string }) {
  return (
    <nav className="seg subnav" aria-label={label}>
      {tabs.map((t) => (
        <Link key={t.href} href={t.href} aria-current={t.href === current ? "page" : undefined}>
          {t.label}
        </Link>
      ))}
    </nav>
  );
}

export const PLAY_TABS: Tab[] = [
  { href: "/play", label: "Vs computer" },
  { href: "/tables", label: "With friends" },
];

export const CHART_TABS: Tab[] = [
  { href: "/ranges", label: "Build a range" },
  { href: "/pushfold", label: "All-in or fold" },
];
