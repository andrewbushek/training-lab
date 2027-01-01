import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
  reactStrictMode: true,
  // Its badge would sit on the phone's first tab.
  devIndicators: false,
  eslint: { ignoreDuringBuilds: true },
};

// Next has loaded .env files before invoking this function. Fail before export:
// NEXT_PUBLIC values are embedded in browser JS, never supplied by Hosting later.
export default function config(phase: string): NextConfig {
  if (phase === "phase-production-build") {
    const { validateBuildConfig } = require("./scripts/build-config.cjs");
    validateBuildConfig(process.env);
  }
  return nextConfig;
}
