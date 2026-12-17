// Builds @ai-sdk/mcp from a vercel/ai checkout into one ESM file, 10 Dec 2026.
// packages/mcp, packages/provider and packages/provider-utils all come from the SAME checkout (same SHA);
// only third-party npm deps (zod, cross-spawn, pkce-challenge, json-schema, @standard-schema/spec, @workflow/serde,
// eventsource-parser) come from <deps>/node_modules. This replaces the repo's pnpm/tsup build (too heavy here);
// tsup also uses esbuild.
// Usage: node build_vercel_mcp.mjs <checkout dir> <deps dir> <out file>
import path from "node:path";
import { createRequire } from "node:module";
import fs from "node:fs";

const [checkout, deps, out] = process.argv.slice(2);
const require = createRequire(path.join(deps, "package.json"));
const esbuild = require("esbuild");
const pk = (p) => path.join(checkout, "packages", p, "src", "index.ts");

await esbuild.build({
  entryPoints: [pk("mcp")],
  bundle: true,
  platform: "node",
  format: "esm",
  target: "node22",
  outfile: out,
  alias: {
    "@ai-sdk/provider": pk("provider"),
    "@ai-sdk/provider-utils": pk("provider-utils"),
  },
  nodePaths: [path.join(deps, "node_modules")],
  banner: { js: "import { createRequire as __cr } from 'node:module'; const require = __cr(import.meta.url);" },
  define: { __PACKAGE_VERSION__: JSON.stringify(JSON.parse(fs.readFileSync(path.join(checkout, "packages", "mcp", "package.json"), "utf8")).version) },
  logLevel: "error",
});
console.log("built", out);
