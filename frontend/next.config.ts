import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Phase-Docker: emit a self-contained `.next/standalone` directory that
  // the runtime image copies in. Drops `node_modules` from ~300 MB to
  // ~30 MB by tracing only the modules Next actually loads at runtime.
  output: "standalone",
  allowedDevOrigins: ["127.0.0.1"],
  async rewrites() {
    const backendUrl = process.env.BACKEND_URL ?? "http://localhost:8000";

    return [
      {
        source: "/api/v1/:path*",
        destination: `${backendUrl}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
