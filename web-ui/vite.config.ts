import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Development: same-origin calls through the Vite proxy to the web backend (127.0.0.1, not
// localhost: on Windows localhost resolves to IPv6 first). In Compose, nginx proxies the same paths.
const backend = process.env.WEB_BACKEND_URL ?? "http://127.0.0.1:18080";
const api = { target: backend, changeOrigin: false };

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    strictPort: true,
    proxy: { "/auth": api, "/screener": api, "/portfolio": api },
  },
  build: { sourcemap: true },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
