// Generate the traveller app's install assets from design/design-tokens.json (no image library needed):
//   app/public/icons/icon-192.png, icon-512.png       teal square, white "O" ring
//   app/public/icons/icon-maskable-512.png             ring kept inside the maskable safe zone (radius 40%)
//   app/public/icons/apple-touch-icon.png (180)        iOS home screen
//   app/public/icons/icon.svg                          browser tab icon
//   app/public/manifest.webmanifest                    name, start_url, scope, display, colours, icons
// Usage: node scripts/gen-pwa-assets.mjs
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { deflateSync } from "node:zlib";

const root = fileURLToPath(new URL("../", import.meta.url));
const tokens = JSON.parse(readFileSync(`${root}design/design-tokens.json`, "utf8"));
const PRIMARY = tokens.color.primary;
const PAGE = tokens.color.page;
const MARK = tokens.color["on-primary"];
const out = `${root}app/public/`;
mkdirSync(`${out}icons`, { recursive: true });

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));

// ---------- minimal PNG encoder (RGB, 8 bit, no filter) ----------

const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const head = Buffer.alloc(8);
  head.writeUInt32BE(data.length, 0);
  head.write(type, 4, "ascii");
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([head.subarray(4), data])), 0);
  return Buffer.concat([head, data, crc]);
}

function png(size, pixel) {
  const raw = Buffer.alloc(size * (size * 3 + 1));
  for (let y = 0; y < size; y++) {
    raw[y * (size * 3 + 1)] = 0; // filter: none
    for (let x = 0; x < size; x++) {
      const [r, g, b] = pixel(x, y);
      const o = y * (size * 3 + 1) + 1 + x * 3;
      raw[o] = r;
      raw[o + 1] = g;
      raw[o + 2] = b;
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 2; // colour type: RGB
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

/** Teal square with a white ring; radii are fractions of the size. 4x4 supersampling smooths the edges. */
function ringIcon(size, outer, inner) {
  const bg = rgb(PRIMARY);
  const fg = rgb(MARK);
  const c = size / 2;
  const ro = outer * size;
  const ri = inner * size;
  return png(size, (x, y) => {
    let hits = 0;
    for (let sy = 0; sy < 4; sy++) {
      for (let sx = 0; sx < 4; sx++) {
        const d = Math.hypot(x + (sx + 0.5) / 4 - c, y + (sy + 0.5) / 4 - c);
        if (d <= ro && d >= ri) hits++;
      }
    }
    const t = hits / 16;
    return bg.map((v, i) => Math.round(v + (fg[i] - v) * t));
  });
}

const files = {
  "icons/icon-192.png": ringIcon(192, 0.32, 0.2),
  "icons/icon-512.png": ringIcon(512, 0.32, 0.2),
  "icons/icon-maskable-512.png": ringIcon(512, 0.26, 0.16),
  "icons/apple-touch-icon.png": ringIcon(180, 0.3, 0.19),
  "icons/icon.svg": `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="${PRIMARY}"/><circle cx="32" cy="32" r="16.6" fill="none" stroke="${MARK}" stroke-width="7.7"/></svg>\n`,
  "manifest.webmanifest": `${JSON.stringify(
    {
      name: "Orbis",
      short_name: "Orbis",
      description: "Plan a Kerala trip, follow it live and adapt when the weather or roads change.",
      start_url: "/",
      scope: "/",
      display: "standalone",
      orientation: "portrait",
      theme_color: PRIMARY,
      background_color: PAGE,
      icons: [
        { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
        { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
        { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
      ],
    },
    null,
    2,
  )}\n`,
};

for (const [name, data] of Object.entries(files)) writeFileSync(`${out}${name}`, data);
console.log(`Wrote ${Object.keys(files).map((f) => `app/public/${f}`).join(", ")}`);
