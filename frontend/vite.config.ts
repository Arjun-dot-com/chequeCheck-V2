import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Development only: the local API the Vite dev server proxies to (production uses vercel.json rewrites).
const api = "http://127.0.0.1:8000";
// Keep in step with frontend/vercel.json (production) - tests/test_phase10_deploy.py checks both against the API routes.
const proxied = ["/auth", "/cheques", "/review-queue", "/checker-queue", "/health", "/healthz", "/audit", "/me", "/users", "/activity", "/scan"];

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: Object.fromEntries(proxied.map((p) => [p, { target: api, changeOrigin: false }])) },
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false },
});
