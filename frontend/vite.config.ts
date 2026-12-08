import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // In development the API runs on :8000; same-origin in production.
    proxy: { "/api": "http://localhost:8000" },
  },
  test: { environment: "jsdom" },
});
