import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  output: "standalone",
  // Keep standalone output at .next/standalone/server.js (the Dockerfile copies that path).
  outputFileTracingRoot: dirname(fileURLToPath(import.meta.url)),
  images: { unoptimized: true }, // no image optimizer endpoint, no remote images (img-src 'self')
};

export default nextConfig;
