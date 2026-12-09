import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Absolute path of ../shared without node:path (no @types/node here); strips the leading "/" of a Windows drive path.
const shared = decodeURIComponent(new URL("../shared", import.meta.url).pathname).replace(/^\/([A-Za-z]:)/, "$1");

// The traveller app. Served by the backend at / in production (app/.env.production: VITE_API_URL= means same origin);
// the dev server runs on 5174 and calls http://localhost:8000 unless VITE_API_URL says otherwise.
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@shared": shared }, dedupe: ["react", "react-dom"] },
  // ../shared and ../docs/examples (the mock plan) are outside this folder.
  server: { port: 5174, strictPort: true, fs: { allow: [".."] } },
  preview: { port: 5174, strictPort: true },
});
