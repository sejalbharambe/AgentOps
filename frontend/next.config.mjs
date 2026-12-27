/** @type {import('next').NextConfig} */
const apiTarget = (process.env.API_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

// Conservative security headers. A strict Content-Security-Policy is
// intentionally not set here: it needs testing against Supabase/Recharts
// in your environment first (see docs/DEPLOYMENT.md).
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
];

const nextConfig = {
  async rewrites() {
    // Browser calls relative /api/v1/... ; Next proxies server-side to the FastAPI backend.
    // In production set API_INTERNAL_URL to the deployed backend origin (server-side only,
    // never NEXT_PUBLIC_*, so the backend URL/credentials are never exposed to the browser).
    return [{ source: "/api/:path*", destination: `${apiTarget}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};
export default nextConfig;
