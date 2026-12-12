import { defineConfig } from 'vite';
import pkg from './package.json';

export default defineConfig({
  define: { __DEVOS_VERSION__: JSON.stringify(pkg.version) },
  build: { outDir: '../src/devos/web_dist', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8765', '/openapi.json': 'http://127.0.0.1:8765' } },
});
