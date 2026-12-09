import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Absolute path of ../shared without node:path (this project has no @types/node); strips the leading "/" of
// a Windows drive path ("/C:/..." -> "C:/...").
const shared = decodeURIComponent(new URL("../shared", import.meta.url).pathname).replace(/^\/([A-Za-z]:)/, "$1");

export default defineConfig(({ command }) => ({
  plugins: [react()],
  // Production builds are served by the backend under /console/; the dev server keeps /.
  base: command === "build" ? "/console/" : "/",
  // Code shared with the traveller app lives in ../shared; react resolves from this project's node_modules.
  resolve: { alias: { "@shared": shared }, dedupe: ["react", "react-dom"] },
  // The mock plan is read from ../docs/examples so there is one copy of it.
  server: { port: 5173, strictPort: true, fs: { allow: [".."] } },
}));
