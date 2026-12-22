// The UI talks only to the local stack: the gateway is on loopback, and the browser reaches it
// through this proxy. In the packaged app Electron serves the files from app://jarvis instead.
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    allowedHosts: true,
    proxy: {
      // Dev only: the gateway answers to the app origin and to loopback, so the proxy presents
      // itself as app://jarvis exactly like the packaged Electron app does.
      "/v1": { target: "http://127.0.0.1:8400", changeOrigin: true, ws: true, headers: { Origin: "app://jarvis" } },
      "/internal": { target: "http://127.0.0.1:8400", changeOrigin: true, headers: { Origin: "app://jarvis" } },
      "/avatar": { target: "http://127.0.0.1:8765", changeOrigin: true, ws: true },
      "/internal/v1/avatar": { target: "http://127.0.0.1:8765", changeOrigin: true },
    },
  },
  // The same proxy for the production bundle: npm run preview serves dist/ to the browser.
  preview: {
    host: "0.0.0.0",
    allowedHosts: true,
    proxy: {
      "/v1": { target: "http://127.0.0.1:8400", changeOrigin: true, ws: true, headers: { Origin: "app://jarvis" } },
      "/internal": { target: "http://127.0.0.1:8400", changeOrigin: true, headers: { Origin: "app://jarvis" } },
      "/avatar": { target: "http://127.0.0.1:8765", changeOrigin: true, ws: true },
      "/internal/v1/avatar": { target: "http://127.0.0.1:8765", changeOrigin: true },
    },
  },
  build: { outDir: "dist" },
});
