import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import cesium from "vite-plugin-cesium";

export default defineConfig({
  plugins: [react(), cesium({ rebuildCesium: true })],
  server: {
    fs: {
      // Allow reading shared contracts/fixtures during local mock-first development
      allow: [".."],
    },
  },
});
