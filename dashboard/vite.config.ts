import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // The mock plan is read from ../docs/examples so there is one copy of it.
  server: { port: 5173, strictPort: true, fs: { allow: [".."] } },
});
