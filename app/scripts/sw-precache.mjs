// Post-build step (npm run build): writes the precache list and a version into dist/sw.js.
// Precached: index.html (as "/"), the manifest, the icons, every built JS and CSS file and the Latin woff2 fonts
// (other font subsets and the .woff fallbacks load from the network when needed).
// The version is a hash of the list, so a new build gets a new cache and the old one is deleted on activate.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const DIST = fileURLToPath(new URL("../dist/", import.meta.url));
const SW = `${DIST}sw.js`;

function walk(dir, prefix = "") {
  return readdirSync(dir).flatMap((name) => {
    const path = `${dir}${name}`;
    return statSync(path).isDirectory() ? walk(`${path}/`, `${prefix}${name}/`) : [`${prefix}${name}`];
  });
}

const keep = (file) =>
  file === "manifest.webmanifest" ||
  file.startsWith("icons/") ||
  /^assets\/.+\.(js|css)$/.test(file) ||
  /^assets\/.+-latin(-ext)?-\d+-normal-.+\.woff2$/.test(file);

const files = walk(DIST).filter(keep).sort();
const urls = ["/", ...files.map((f) => `/${f}`)];

const hash = createHash("sha256");
for (const f of files) hash.update(f).update(readFileSync(`${DIST}${f}`));
hash.update(readFileSync(`${DIST}index.html`));
const version = hash.digest("hex").slice(0, 12);

const source = readFileSync(SW, "utf8");
if (!source.includes('["__ORBIS_PRECACHE__"]') || !source.includes("__ORBIS_SW_VERSION__")) {
  throw new Error("dist/sw.js has no placeholders: was it built from app/public/sw.js?");
}
writeFileSync(SW, source.replace('["__ORBIS_PRECACHE__"]', JSON.stringify(urls)).replace("__ORBIS_SW_VERSION__", version));
console.log(`sw.js: ${urls.length} files precached, version ${version}`);
