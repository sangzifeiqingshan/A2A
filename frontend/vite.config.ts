import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      // Analysis may run up to the backend budget (260s); the proxy must not cut it short.
      '/api': { target: 'http://127.0.0.1:18000', changeOrigin: false, timeout: 300000, proxyTimeout: 300000 },
    },
  },
  build: { chunkSizeWarningLimit: 1100 },
})
