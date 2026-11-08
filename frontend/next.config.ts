import type { NextConfig } from 'next';

const config: NextConfig = {
  poweredByHeader: false,
  trailingSlash: true,
  // No personal information is rendered or cached on the Next.js server.
  async headers() {
    return [{ source: '/app/:path*', headers: [
      { key: 'Cache-Control', value: 'private, no-store, max-age=0' },
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'X-Frame-Options', value: 'DENY' },
      { key: 'Referrer-Policy', value: 'same-origin' },
    ] }];
  },
};
export default config;
