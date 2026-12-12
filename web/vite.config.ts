import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // In development the API runs separately (uvicorn on :8000); in production it serves this build.
  server: { proxy: { "/api": "http://localhost:8000" } },
});
