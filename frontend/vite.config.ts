import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    // Local dev: forward /api calls to FastAPI on port 8000
    proxy: { '/api': 'http://localhost:8000' },
  },
  build: {
    // Production build goes into the backend, which serves it as static files
    outDir: '../backend/static',
    emptyOutDir: true,
  },
})
