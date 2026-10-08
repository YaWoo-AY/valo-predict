import type { NextConfig } from "next";

// Static export: `npm run build` writes plain HTML/JS to out/, which any static host can serve.
const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
};

export default nextConfig;
