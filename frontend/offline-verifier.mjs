import { readFileSync } from "node:fs";

// Both the report QR and offline buyers use the same self-contained verifier page.
const file = new URL("../verifier/index.html", import.meta.url);
const route = "verifier/index.html";

/** @type {import("vite").Plugin} */
export const offlineVerifier = {
  name: "offline-verifier",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      if (req.url?.split("?")[0] !== "/" + route) return next();
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      res.end(readFileSync(file));
    });
  },
  generateBundle() {
    this.emitFile({ type: "asset", fileName: route, source: readFileSync(file) });
  },
};
