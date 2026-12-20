import type { NextConfig } from "next";

// Everything the pages use comes from this site; images also come from the coin
// image host. Inline scripts are needed by Next.js and the theme script. The
// development server additionally evaluates code for hot reloading.
const dev = process.env.NODE_ENV === 'development';
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ''}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: https:",
  "font-src 'self' data:",
  `connect-src 'self'${dev ? ' ws:' : ''}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ');

const nextConfig: NextConfig = {
  // Dev-only. The server binds 0.0.0.0, so it is reachable as 127.0.0.1 and via
  // the LAN IP, but Next only trusts `localhost` by default and blocks
  // /_next/webpack-hmr from any other origin. That kills HMR and reload-loops
  // the page, which looks like a broken or stale build rather than a config
  // block. Listing the other origins we actually browse from avoids that.
  allowedDevOrigins: ['127.0.0.1'],
  poweredByHeader: false,
  // Baseline security headers on every response. Vercel already redirects
  // http to https; HSTS tells browsers never to try plain http again.
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'Strict-Transport-Security', value: 'max-age=63072000; includeSubDomains' },
          { key: 'Content-Security-Policy', value: contentSecurityPolicy },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=(), payment=()' },
        ],
      },
    ];
  },
};

export default nextConfig;
