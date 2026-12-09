import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

// The SPA is served by the Worker's static assets (worker/wrangler.jsonc assets.directory = ../web/dist).
// In `vite dev`, /api is proxied to a local `wrangler dev` (default port 8787).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    proxy: { '/api': { target: 'http://127.0.0.1:8787' } },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
    // Never inline assets as data: URLs; the CSP in public/_headers stays strict.
    assetsInlineLimit: 0,
    rolldownOptions: {
      output: {
        // Long-lived vendor chunks (cached as immutable assets); app code changes more often.
        codeSplitting: {
          groups: [
            { name: 'charts', test: /node_modules[\\/].*(recharts|d3-|victory-vendor|decimal\.js|es-toolkit|immer|reselect|redux)/ },
            { name: 'react', test: /node_modules[\\/].*(react|react-dom|scheduler|react-router|@tanstack)[\\/]/ },
            { name: 'ui', test: /node_modules[\\/].*(@radix-ui|@floating-ui|lucide-react|class-variance-authority|clsx|tailwind-merge)/ },
          ],
        },
      },
    },
  },
});
