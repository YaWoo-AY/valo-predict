import type { Metadata, Viewport } from "next";
import Link from "next/link";
import "./globals.css";
import { NavLinks } from "@/components/NavLinks";
import { getMeta } from "@/lib/data";
import { shortDate } from "@/lib/format";
import { BASE_PATH, SITE_DESCRIPTION, SITE_TITLE, SITE_URL, preview } from "@/lib/site";

export const metadata: Metadata = {
  metadataBase: new URL(`${SITE_URL}/`),
  ...preview(SITE_TITLE, SITE_DESCRIPTION),
  icons: { icon: `${BASE_PATH}/icon.svg` },
};

export const viewport: Viewport = { themeColor: "#0a0c0f" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const meta = getMeta();
  return (
    <html lang="en">
      <body className="min-h-screen">
        <header className="sticky top-0 z-20 border-b border-line bg-bg/90 backdrop-blur">
          <nav className="mx-auto flex max-w-6xl flex-col gap-1.5 px-5 pt-3 pb-1.5 sm:flex-row sm:items-center sm:gap-8 sm:py-3">
            <Link href="/" className="flex shrink-0 items-center gap-2 font-mono text-sm font-semibold tracking-wider">
              <span className="inline-block h-3 w-3 rotate-45 bg-a" aria-hidden />
              VALO<span className="text-mute">·</span>PREDICT
            </Link>
            <NavLinks />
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
