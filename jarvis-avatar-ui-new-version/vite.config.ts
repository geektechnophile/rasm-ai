import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({ plugins: [react()], base: './', server: { allowedHosts: true }, preview: { allowedHosts: true }, build: { target: 'es2022', chunkSizeWarningLimit: 1200 } });
