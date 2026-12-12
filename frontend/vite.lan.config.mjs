import { readFileSync } from "node:fs";
import { join } from "node:path";
import { mergeConfig } from "vite";
import base from "./vite.config.ts";

const folder = join(process.env.LOCALAPPDATA, "InspectChain", "tls");
export default mergeConfig(base, {
  define: { "import.meta.env.VITE_API_BASE": JSON.stringify("/api") },
  server: {
    host: "0.0.0.0",
    https: {
      cert: readFileSync(join(folder, "lan.pem")),
      key: readFileSync(join(folder, "lan-key.pem")),
    },
    proxy: {
      "/api/": {
        target: "http://127.0.0.1:" + (process.env.PORT || "8000"),
        changeOrigin: true,
        rewrite: path => path.slice(4),
      },
    },
  },
});
