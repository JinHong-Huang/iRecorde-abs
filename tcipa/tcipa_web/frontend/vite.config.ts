import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import path from 'node:path'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:18090',
        changeOrigin: true,
      },
      '/assets': {
        target: 'http://127.0.0.1:18090',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://127.0.0.1:18090',
        ws: true,
      },
    },
  },
  build: {
    outDir: path.resolve(__dirname, '../backend/static'),
    emptyOutDir: true,
  },
})
