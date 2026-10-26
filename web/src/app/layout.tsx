import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { getMeta } from "@/lib/data";
import { shortDate } from "@/lib/format";

export const metadata: Metadata = {
  title: "valo-predict · pro Valorant match odds",
  description: "Map-by-map win probabilities for VCT matches, with a public track record.",
};

const NAV = [
  { href: "/", label: "Upcoming" },
  { href: "/simulator/", label: "Simulator" },
  { href: "/track-record/", label: "Track record" },
  { href: "/teams/", label: "Teams" },
  { href: "/about/", label: "Method" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const meta = getMeta();
  return (
    <html lang="en">
      <body className="min-h-screen">
        <header className="border-b border-line bg-bg/90 backdrop-blur sticky top-0 z-20">
          <nav className="mx-auto flex max-w-6xl items-center gap-6 px-5 py-3">
            <Link href="/" className="flex items-center gap-2 font-mono text-sm font-semibold tracking-wider">
              <span className="inline-block h-3 w-3 rotate-45 bg-a" aria-hidden />
              VALO<span className="text-mute">·</span>PREDICT
            </Link>
            <ul className="flex flex-wrap gap-5 text-sm text-mute">
              {NAV.map((n) => (
                <li key={n.href}>
                  <Link href={n.href} className="hover:text-ink transition-colors">
                    {n.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        </header>
        <main className="mx-auto max-w-6xl px-5 py-8">{children}</main>
        <footer className="mt-16 border-t border-line">
          <div className="mx-auto flex max-w-6xl flex-wrap justify-between gap-3 px-5 py-6 text-xs text-faint">
            <span>
              Model {meta.model_version} · data to {meta.data_cutoff ? shortDate(meta.data_cutoff) : "n/a"} · updated{" "}
              {shortDate(meta.generated_at)}
            </span>
            <span>
              A fan project. Not affiliated with or endorsed by Riot Games. Match data from VLR.gg.
            </span>
          </div>
        </footer>
      </body>
    </html>
  );
}
