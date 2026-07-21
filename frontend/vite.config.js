import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the API lives on another port, so /api is proxied to it.
// In production the frontend is static files and something in front (nginx,
// or your ingress) routes /api to the backend -- see frontend/nginx.conf.
const backend = process.env.BACKEND_URL || 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: backend, changeOrigin: true },
    },
  },
  build: { outDir: 'dist', sourcemap: true },
})
