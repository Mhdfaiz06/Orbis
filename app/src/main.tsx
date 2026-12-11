// Self-hosted fonts (app/design.md section 2): one family, Inter, at 400/500/600 and 700 for the hero only.
// Latin only, swap, so it works offline.
import "@fontsource/inter/latin-400.css";
import "@fontsource/inter/latin-500.css";
import "@fontsource/inter/latin-600.css";
import "@fontsource/inter/latin-700.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import { captureInstallPrompt } from "./pwa/install";
import { registerServiceWorker } from "./pwa/register";
import "./theme.css";
import "./app.css";
import "./ui/ui.css";
import "./screens/screens.css";

captureInstallPrompt();
registerServiceWorker();

createRoot(document.getElementById("root") as HTMLElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
