import fs from "node:fs";
import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const docs = path.resolve(import.meta.dirname, "../docs");

/** docs/data is written by scripts/export_web_data.py. Serve it in dev; leave it in place on build. */
function docsData(): Plugin {
  return {
    name: "docs-data",
    configureServer(server) {
      server.middlewares.use("/data", (req, res, next) => {
        const file = path.join(docs, "data", path.basename((req.url ?? "").split("?")[0]));
        if (!fs.existsSync(file)) return next();
        res.setHeader("Content-Type", "application/json");
        fs.createReadStream(file).pipe(res);
      });
    },
    buildStart() {
      // Only the hashed bundles are ours to clear; docs/ also holds data and the leaderboard JSON.
      if (this.meta.watchMode === false && process.env.NODE_ENV === "production")
        fs.rmSync(path.join(docs, "assets"), { recursive: true, force: true });
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), tailwindcss(), docsData()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  build: { outDir: docs, emptyOutDir: false, chunkSizeWarningLimit: 1400 },
});
