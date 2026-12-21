import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Built files go straight into the Python package; Flask serves them at /static/.
// `npm run dev` proxies /api to the Python server on :8080 for live development.
export default defineConfig({
  plugins: [react()],
  base: '/static/',
  build: { outDir: '../elm_tracker/web_static', emptyOutDir: true, sourcemap: false },
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8080' } },
});
