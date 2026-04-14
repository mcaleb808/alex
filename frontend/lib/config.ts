// API base URL resolution.
//
// Three deployment shapes to support:
//   1. Local dev (`npm run dev` on http://localhost:3000)
//        → API at http://localhost:8000
//   2. AWS (NextJS static export served by CloudFront, API Gateway under /api/*)
//        → relative path '' so the same hostname routes to API Gateway
//   3. GCP (NextJS SSR on Cloud Run, API on a different Cloud Run host)
//        → absolute https URL of the API service, baked in at build time as
//          NEXT_PUBLIC_API_URL
//
// Resolution order: explicit env var → localhost dev → '' (same-origin AWS).
export const getApiUrl = () => {
  // Build-time override wins. NextJS inlines NEXT_PUBLIC_* into client bundles,
  // so this works in the browser too once the build sets it.
  const fromEnv = process.env.NEXT_PUBLIC_API_URL;
  if (fromEnv && fromEnv.length > 0) {
    return fromEnv.replace(/\/$/, "");
  }

  if (typeof window !== "undefined") {
    if (window.location.hostname === "localhost") {
      return "http://localhost:8000";
    }
    return "";
  }
  return "";
};

export const API_URL = getApiUrl();