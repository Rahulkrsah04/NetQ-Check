import os from 'node:os'
import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const BACKEND_PROXY = {
  '/health': { target: 'http://127.0.0.1:5001', changeOrigin: true },
  '/preprocess': { target: 'http://127.0.0.1:5001', changeOrigin: true },
  '/ocr': { target: 'http://127.0.0.1:5001', changeOrigin: true },
  '/compliance': { target: 'http://127.0.0.1:5001', changeOrigin: true },
  '/api': { target: 'http://127.0.0.1:5001', changeOrigin: true },
}

export default defineConfig({
  // Store Vite pre-bundle cache outside OneDrive-synced node_modules to prevent Windows EPERM locks on rmdir.
  cacheDir: path.join(os.tmpdir(), 'netq-check-vite-cache'),
  plugins: [react()],
  base: './',
  build: {
    chunkSizeWarningLimit: 1600,
    rollupOptions: {
      output: {
        manualChunks(id) {
          // Normalize Windows backslashes to forward slashes for cross-platform compatibility
          const normalizedId = id.replace(/\\/g, '/');

          // Ignore synthetic/virtual modules (e.g. \0vite/preload-helper.js)
          if (!normalizedId.includes('/node_modules/')) {
            return undefined;
          }

          // React core ecosystem (including React DOM, React Router, Scheduler, and JSX runtime)
          if (
            normalizedId.includes('/node_modules/react/') ||
            normalizedId.includes('/node_modules/react-dom/') ||
            normalizedId.includes('/node_modules/react-router/') ||
            normalizedId.includes('/node_modules/react-router-dom/') ||
            normalizedId.includes('/node_modules/scheduler/')
          ) {
            return 'vendor-react';
          }

          // Shared UI component libraries used across public and root layouts
          if (
            normalizedId.includes('/node_modules/lucide-react/') ||
            normalizedId.includes('/node_modules/react-hot-toast/') ||
            normalizedId.includes('/node_modules/@headlessui/')
          ) {
            return 'vendor-ui';
          }

          // Date formatting utilities shared across authenticated views
          if (normalizedId.includes('/node_modules/date-fns/')) {
            return 'vendor-date';
          }

          // Heavy libraries (recharts, jspdf, react-dropzone) are NOT assigned to static initial chunks.
          // Rollup naturally splits them to their lazy route consumers and dynamic import sites.
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    open: false,
    proxy: BACKEND_PROXY,
  },
  preview: {
    port: 5173,
    proxy: BACKEND_PROXY,
  },
})
