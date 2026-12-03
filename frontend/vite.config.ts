import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API listens on 8000 inside Compose and on 8247 natively. changeOrigin keeps the Host header
// aligned with the API's allowlist. UI port 5247 (5200 + project number 47).
const target = process.env.P47_API_URL || "http://127.0.0.1:8247";
const proxy = Object.fromEntries(
  ["/api", "/health", "/openapi.json", "/docs"].map((path) => [path, { target, changeOrigin: true }]),
);

export default defineConfig({
  plugins: [react()],
  server: { proxy, port: 5247, strictPort: true, host: "127.0.0.1" },
  preview: { proxy, port: 5247, strictPort: true, host: "127.0.0.1" },
});
