import ts from 'typescript';
import { localize } from '../../i18n/localize.mjs';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';

export default defineConfig({
  plugins: [localize(ts), react()],
  resolve: {
    alias: {
      '@artemis-i18n': path.resolve(__dirname, '../../i18n/index.ts'),
      '@artemis-os/on-screen-keyboard': path.resolve(__dirname, '../../onscreen-keyboard/src/index.ts'),
      react: path.resolve(__dirname, 'node_modules/react'),
      'react-dom': path.resolve(__dirname, 'node_modules/react-dom'),
    },
    dedupe: ['react', 'react-dom'],
  },
  server: {
    fs: {
      allow: [
        path.resolve(__dirname, '../../i18n'),
        path.resolve(__dirname, '../../../release-note-images'),
        path.resolve(__dirname),
        path.resolve(__dirname, '../../onscreen-keyboard'),
        path.resolve(__dirname, '../assets/HOU1.png'),
      ],
    },
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8764',
    },
  },
});
