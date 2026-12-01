import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import adapter from "@sveltejs/adapter-static";
import { enhancedImages } from "@sveltejs/enhanced-img";
import { sveltekit } from "@sveltejs/kit/vite";
import Icons from "unplugin-icons/vite";
import { defineConfig } from "vite";
import site from "./site.json" with { type: "json" };

const pagesBase = new URL(site.url).pathname.replace(/\/+$/, "") as "" | `/${string}`;

// Generate the route when Vite loads its config. RPM page edits intentionally take effect on restart.
const rpmPage = readFileSync(new URL("../linux/packaging/rpm/page.svelte", import.meta.url));
const rpmRouteDir = new URL("./src/routes/rpm/", import.meta.url);
const rpmRoute = new URL("+page.svelte", rpmRouteDir);
if (!existsSync(rpmRoute) || !rpmPage.equals(readFileSync(rpmRoute))) {
  mkdirSync(rpmRouteDir, { recursive: true });
  writeFileSync(rpmRoute, rpmPage);
}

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
