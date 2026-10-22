/// <reference types="vitest/config" />
import { defineConfig, type PluginOption } from "vite";
import react from "@vitejs/plugin-react";
import { mockApi } from "./mock/server.ts";

// VITE_MOCK=1 swaps the backend for an in-process mock of docs/API-CONTRACT.md.
// The mock lives only in the dev/preview server (Node side); it is never part of the browser bundle.
const MOCK = process.env.VITE_MOCK === "1";
const target = process.env.API_TARGET || "http://localhost:9000";
const proxy = MOCK
  ? undefined
  : Object.fromEntries(["/api", "/v1", "/openai", "/mcp"].map((p) => [p, { target, changeOrigin: true, ws: false }]));

const plugins: PluginOption[] = [react()];
if (MOCK) plugins.push(mockApi());

export default defineConfig({
  plugins,
  server: { host: true, port: 5173, strictPort: true, proxy },
  preview: { host: true, port: 4173, proxy },
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 600 },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
