/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the API runs at :8000 (`krishicast serve`); proxying /api means the
// browser sees one origin, so no CORS setup is needed locally.
const api = process.env.KRISHICAST_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": api, "/health": api } },
  preview: { proxy: { "/api": api, "/health": api } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
  },
});
