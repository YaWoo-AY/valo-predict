// Site address and shared link-preview (Open Graph / Twitter) metadata. Evaluated at build time.
import type { Metadata } from "next";

/** "/valo-predict" on GitHub Pages (set by the workflow), "" locally. */
export const BASE_PATH = process.env.BASE_PATH ?? "";
/** Absolute address of the site's root, e.g. https://yawoo-ay.github.io/valo-predict */
export const SITE_URL = (process.env.SITE_URL ?? "https://yawoo-ay.github.io") + BASE_PATH;

export const SITE_NAME = "valo-predict";
export const SITE_TITLE = "valo-predict · pro Valorant match odds";
export const SITE_DESCRIPTION =
  "Map-by-map win probabilities for VCT matches, from a model trained on every pro match since 2023, with a public track record.";

const OG_IMAGE = { url: `${SITE_URL}/og.png`, width: 1200, height: 630, alt: "valo-predict: pro Valorant match odds" };

/** Link-preview metadata for one page. `path` is the page's route, e.g. "/teams/". */
export function preview(title: string, description: string, path = "/"): Metadata {
  return {
    title,
    description,
    alternates: { canonical: `${SITE_URL}${path}` },
    openGraph: {
      type: "website",
      siteName: SITE_NAME,
      title,
      description,
      url: `${SITE_URL}${path}`,
      images: [OG_IMAGE],
    },
    twitter: { card: "summary_large_image", title, description, images: [OG_IMAGE.url] },
  };
}
