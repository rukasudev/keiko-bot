import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const fonts = join(root, "node_modules", "@fontsource", "inter", "files");

mkdirSync(join(root, "public", "fonts"), { recursive: true });
for (const weight of [400, 500]) {
  copyFileSync(join(fonts, `inter-latin-${weight}-normal.woff2`), join(root, "public", "fonts", `inter-${weight}.woff2`));
}
await build({
  entryPoints: { early: join(root, "src", "page", "early.ts"), room: join(root, "src", "page", "main.ts") },
  bundle: true,
  format: "esm",
  target: "es2022",
  minify: true,
  sourcemap: true,
  outdir: join(root, "public"),
  logLevel: "warning",
});
