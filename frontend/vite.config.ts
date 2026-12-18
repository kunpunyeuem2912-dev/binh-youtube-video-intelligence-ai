import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Host được phép gọi dev server. Mặc định chỉ localhost; thêm host khác qua biến
// VITE_ALLOWED_HOSTS (phân tách bằng dấu phẩy) khi chạy sau proxy/tunnel.
const extraHosts = (process.env.VITE_ALLOWED_HOSTS ?? "")
  .split(",")
  .map((host) => host.trim())
  .filter(Boolean);

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    allowedHosts: ["localhost", "127.0.0.1", ...extraHosts],
    proxy: {
      "/api": {
        // Dev: API chạy ở cổng 8000 (docker compose hoặc uvicorn), SPA ở 5173.
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
      },
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
