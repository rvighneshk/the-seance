import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// base "./" keeps every asset URL relative so the build works on any static host.
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: { host: true, port: 5173, watch: { usePolling: true } },
  preview: { host: true, port: 4173 },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
  },
});
