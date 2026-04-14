import type { NextConfig } from "next";

// `NEXT_OUTPUT_MODE=ssr` switches the build to a Node-server SSR build that
// runs on Cloud Run (GCP path). Default is `export` so the AWS path keeps
// shipping a static bundle to S3 + CloudFront.
const isSSR = process.env.NEXT_OUTPUT_MODE === "ssr";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: isSSR ? "standalone" : "export",
  images: {
    unoptimized: true,
  },
  trailingSlash: false,
};

export default nextConfig;
