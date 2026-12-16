import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';

const extensionDirectory = path.resolve(__dirname, '../webkiosk/dismiss_extension');

export default defineConfig({
  plugins: [react()],
  // Content scripts run without Node's `process` global. Force React's
  // CommonJS environment selector to its browser production branch at build
  // time so the generated extension asset has no runtime `process` access.
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
  },
  resolve: {
    alias: {
      '@artemis-os/on-screen-keyboard': path.resolve(__dirname, '../../onscreen-keyboard/src/index.ts'),
      react: path.resolve(__dirname, 'node_modules/react'),
      'react-dom': path.resolve(__dirname, 'node_modules/react-dom'),
    },
    dedupe: ['react', 'react-dom'],
  },
  build: {
    emptyOutDir: false,
    outDir: extensionDirectory,
    lib: {
      entry: path.resolve(__dirname, 'src/webkiosk-osk.tsx'),
      formats: ['iife'],
      name: 'ArtemisWebkioskOsk',
      fileName: () => 'onscreen-keyboard.js',
      cssFileName: 'onscreen-keyboard',
    },
  },
});
