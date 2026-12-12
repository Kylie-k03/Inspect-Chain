/// <reference types="vitest" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { offlineVerifier } from "./offline-verifier.mjs";

// The API base comes from VITE_API_BASE (default http://localhost:8000), see src/lib/api.ts.
export default defineConfig({
  plugins: [react(), offlineVerifier],
  server: { port: 5173, strictPort: true },
  preview: { port: 4173, strictPort: true },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
