import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';

const backendHttp = process.env.VITE_BACKEND_HTTP || 'http://127.0.0.1:8080';
const backendWs = process.env.VITE_BACKEND_WS || 'ws://127.0.0.1:8765';

export default defineConfig({
  plugins: [react()],
  build: {
    chunkSizeWarningLimit: 650,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.indexOf('node_modules/react') !== -1 || id.indexOf('node_modules/scheduler') !== -1) return 'react';
          if (id.indexOf('node_modules/@a2ui') !== -1 || id.indexOf('node_modules/zod') !== -1) return 'a2ui';
        },
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: backendHttp,
        changeOrigin: true,
      },
      '/ws': {
        target: backendWs,
        ws: true,
        changeOrigin: true,
      },
    },
  },
});
