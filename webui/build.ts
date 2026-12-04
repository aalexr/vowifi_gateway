// Production build: index.html -> dist/ (what the manager serves). Views are lazy-loaded
// (src/views/index.ts), so splitting gives each tab its own chunk and keeps JsSIP out of
// everything but the Softphone view.
import { rmSync } from "node:fs";
import tailwind from "bun-plugin-tailwind";
import preactAlias from "./preact-alias";

const outdir = `${import.meta.dir}/dist`;
rmSync(outdir, { recursive: true, force: true });

const result = await Bun.build({
  entrypoints: [`${import.meta.dir}/index.html`],
  outdir,
  target: "browser",
  splitting: true,
  minify: true,
  plugins: [tailwind, preactAlias],
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
});

for (const log of result.logs) console.error(log);
if (!result.success) process.exit(1);

for (const out of result.outputs) {
  const kb = (out.size / 1024).toFixed(1).padStart(8);
  console.log(`${kb} kB  ${out.path.slice(outdir.length + 1)}`);
}
