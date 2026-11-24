import type { NextConfig } from "next";

// Static export: `npm run build` writes plain HTML/JS to out/, which any static host can serve.
// BASE_PATH is set by the GitHub Pages workflow (the site lives at /<repo>/); empty locally.
const nextConfig: NextConfig = {
  output: "export",
  basePath: process.env.BASE_PATH || undefined,
  images: { unoptimized: true },
  trailingSlash: true,
};

export default nextConfig;
