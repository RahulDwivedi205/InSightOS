import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Other lockfiles further up the disk otherwise make Next guess the wrong root.
  outputFileTracingRoot: path.join(__dirname),
};

export default nextConfig;
