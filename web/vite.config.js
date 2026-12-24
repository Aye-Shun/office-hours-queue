import { defineConfig } from 'vite';

export default defineConfig({
  // JSX is compiled by Vite itself, so there is no React plugin. It only adds hot reloading.
  esbuild: { jsx: 'automatic' },
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', ws: true } } },
});
