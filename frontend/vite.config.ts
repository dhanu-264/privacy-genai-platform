import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const target = process.env.GATEWAY_URL ?? "http://localhost:8000";
const proxy = { "/admin": target, "/v1": target, "/health": target };

export default defineConfig({ plugins: [react()], server: { proxy }, preview: { proxy } });
