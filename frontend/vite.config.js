// Vite config: builds the Vue dashboard straight into the Flask app's
// static directory, so `uv run analyzer-web` serves the built assets
// with no Node runtime involved at request time.
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  base: "/stocks/",
  build: {
    // land inside the Flask blueprint's static folder
    outDir: "../src/analyzer/stocks/static/dashboard",
    emptyOutDir: true,
  },
  server: {
    // `npm run dev` proxies API calls to the Flask dev server
    proxy: {
      "/api": "http://127.0.0.1:5000",
    },
  },
});
