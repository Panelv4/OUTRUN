/** @type {import('next').NextConfig} */
const API_TARGET = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8000";

module.exports = {
  reactStrictMode: true,
  // Same-origin /api proxy: the browser never needs to reach the API host
  // directly (works in Docker, on localhost, and behind a preview URL).
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_TARGET}/api/:path*` }];
  },
};
