import adapter from "@sveltejs/adapter-static";
import { enhancedImages } from "@sveltejs/enhanced-img";
import { sveltekit } from "@sveltejs/kit/vite";
import Icons from "unplugin-icons/vite";
import { defineConfig } from "vite";
import site from "./site.json" with { type: "json" };

const pagesBase = new URL(site.url).pathname.replace(/\/+$/, "") as "" | `/${string}`;

export default defineConfig({
  plugins: [
    enhancedImages(),
    sveltekit({
      adapter: adapter(),
      paths: { base: process.env.PLEZY_PAGES === "true" ? pagesBase : "" },
    }),
    Icons({ compiler: "svelte" }),
  ],
  preview: { allowedHosts: ["*"] },
});
