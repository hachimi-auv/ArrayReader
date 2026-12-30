import { defineConfig } from 'vitest/config';
import { fileURLToPath, URL } from 'node:url';

// Performance benchmark runner (not part of the regular unit test command).
export default defineConfig({
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  test: {
    environment: 'node',
    include: ['tests/perf/**/*.test.ts'],
    testTimeout: 180000
  }
});
