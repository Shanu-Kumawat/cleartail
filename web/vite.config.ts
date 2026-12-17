import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    fs: {
      // Allow reading shared contracts/fixtures during local mock-first development
      allow: [".."],
    },
  },
});
