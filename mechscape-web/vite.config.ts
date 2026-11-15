import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Python service (mechscape serve) runs on 8760 by default.
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.MECHSCAPE_SERVER ?? "http://127.0.0.1:8760",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
        ws: true,
      },
    },
  },
});
