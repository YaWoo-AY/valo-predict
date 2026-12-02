"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [
  { href: "/", label: "Upcoming" },
  { href: "/simulator/", label: "Simulator" },
  { href: "/track-record/", label: "Track record" },
  { href: "/teams/", label: "Teams" },
  { href: "/players/", label: "Players" },
  { href: "/about/", label: "Method" },
];

/** Top navigation. On phones it is one row that scrolls sideways instead of wrapping. */
export function NavLinks() {
  const raw = usePathname() ?? "/";   // without the base path
  const path = raw.endsWith("/") ? raw : `${raw}/`;
  const active = (href: string) =>
    href === "/" ? path === "/" || path.startsWith("/match/") : path.startsWith(href);
  return (
    <ul className="-mx-5 flex gap-5 overflow-x-auto px-5 text-sm whitespace-nowrap text-mute [scrollbar-width:none] sm:mx-0 sm:px-0">
      {NAV.map((n) => {
        const on = active(n.href);
        return (
          <li key={n.href}>
            <Link
              href={n.href}
              aria-current={on ? "page" : undefined}
              className={`block border-b-2 py-1 transition-colors ${
                on ? "border-a text-ink" : "border-transparent hover:text-ink"
              }`}
            >
              {n.label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
