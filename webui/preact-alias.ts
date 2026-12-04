// Bun plugin: run React-ecosystem code on Preact. Rewrites `react` / `react-dom` imports
// (ours and those inside node_modules, e.g. react-router and lucide-react) to
// preact/compat. tsconfig.json `paths` only types them: Bun applies those to our own
// sources, not to packages, so the bundler needs this too. Used by build.ts and, through
// bunfig.toml, by the dev server.
import type { BunPlugin } from "bun";

const targets: Record<string, string> = {
  react: "preact/compat",
  "react-dom": "preact/compat",
  "react-dom/client": "preact/compat/client",
  "react/jsx-runtime": "preact/jsx-runtime",
  "react/jsx-dev-runtime": "preact/jsx-dev-runtime",
};

const preactAlias: BunPlugin = {
  name: "preact-alias",
  setup(build) {
    build.onResolve({ filter: /^react(-dom)?(\/.*)?$/ }, ({ path }) => {
      const target = targets[path];
      if (!target)
        throw new Error(`preact-alias: no preact/compat mapping for "${path}"`);
      return { path: Bun.resolveSync(target, import.meta.dir) };
    });
  },
};

export default preactAlias;
