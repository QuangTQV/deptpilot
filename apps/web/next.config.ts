import type { NextConfig } from "next";

// The browser only talks to this app; /api/* is proxied to FastAPI so the HttpOnly
// session cookie stays first-party. Every permission check happens in the API.
const API = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8090";

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  // Our pages may only be framed by our own pages. (Proxied /api responses carry the API's
  // own headers; the invoice file sets frame-ancestors 'self' there.)
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  { key: "Content-Security-Policy", value: "frame-ancestors 'self'" },
  { key: "Referrer-Policy", value: "same-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API}/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
