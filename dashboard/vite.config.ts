import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig(({ command }) => ({
  plugins: [react()],
  // Production builds are served by the backend under /console/; the dev server keeps /.
  base: command === "build" ? "/console/" : "/",
  // The mock plan is read from ../docs/examples so there is one copy of it.
  server: { port: 5173, strictPort: true, fs: { allow: [".."] } },
}));
