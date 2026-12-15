import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.API_PROXY ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": api } },
  preview: { port: 5173, proxy: { "/api": api } },
});
