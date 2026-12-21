import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The Docker image (web/Dockerfile) runs the self-contained server Next writes with
  // "standalone". Vercel builds without NEXT_OUTPUT and is unaffected.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
};

export default nextConfig;
