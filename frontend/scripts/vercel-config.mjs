/**
 * Writes vercel.json so that Vercel serves the built UI and proxies /api/* to the
 * backend. Because the browser only ever talks to the Vercel domain, cookies stay
 * first-party and no CORS setup is needed.
 *
 *   BACKEND_URL=https://api.example.com node scripts/vercel-config.mjs
 */
import { writeFileSync } from "node:fs";

const raw = process.env.BACKEND_URL ?? process.argv[2];
if (!raw) {
  console.error("Usage: BACKEND_URL=https://your-backend node scripts/vercel-config.mjs");
  process.exit(1);
}
const url = new URL(raw);
if (url.protocol !== "https:") throw new Error("BACKEND_URL must use https:// (audio and cookies travel over it).");
const backend = url.origin;

const config = {
  $schema: "https://openapi.vercel.sh/vercel.json",
  framework: "vite",
  installCommand: "npm ci",
  buildCommand: "npm run build",
  outputDirectory: "dist",
  rewrites: [
    { source: "/api/:path*", destination: `${backend}/api/:path*` },
    { source: "/(.*)", destination: "/index.html" },
  ],
  headers: [
    {
      source: "/(.*)",
      headers: [
        { key: "Permissions-Policy", value: "microphone=(self), camera=(), geolocation=()" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    },
    { source: "/assets/(.*)", headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }] },
  ],
};
writeFileSync(new URL("../vercel.json", import.meta.url), JSON.stringify(config, null, 2) + "\n");
console.log(`vercel.json written: /api/* -> ${backend}/api/*`);
