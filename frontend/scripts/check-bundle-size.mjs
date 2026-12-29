// Bundle budget gate - run after `npm run build`.
// Catches silent JS/CSS regressions using gzip sizes (what nginx serves).
import { readFileSync, readdirSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";

const ASSETS = "dist/assets";
const MAX_CHUNK_KB = 80;
const MAX_TOTAL_JS_KB = 270;
const MAX_TOTAL_CSS_KB = 40;

const files = readdirSync(ASSETS, { withFileTypes: true })
    .filter((entry) => entry.isFile() && /\.(js|css)$/.test(entry.name))
    .map((entry) => entry.name);

if (files.length === 0) {
    console.error(`No JS/CSS assets in ${ASSETS} - run npm run build first.`);
    process.exit(1);
}

let totalJs = 0;
let totalCss = 0;
let failed = false;

for (const file of files.sort()) {
    const gzipKb = gzipSync(readFileSync(join(ASSETS, file))).length / 1024;
    if (file.endsWith(".js")) totalJs += gzipKb;
    else totalCss += gzipKb;
    if (gzipKb > MAX_CHUNK_KB) {
        failed = true;
        console.error(
            `FAIL ${file}: ${gzipKb.toFixed(1)} KB gzip > ${MAX_CHUNK_KB} KB chunk budget`
        );
    }
}

if (totalJs > MAX_TOTAL_JS_KB) {
    failed = true;
    console.error(
        `FAIL total JS: ${totalJs.toFixed(1)} KB gzip > ${MAX_TOTAL_JS_KB} KB budget`
    );
}
if (totalCss > MAX_TOTAL_CSS_KB) {
    failed = true;
    console.error(
        `FAIL total CSS: ${totalCss.toFixed(1)} KB gzip > ${MAX_TOTAL_CSS_KB} KB budget`
    );
}

console.log(
    `Bundle budget: JS ${totalJs.toFixed(1)}/${MAX_TOTAL_JS_KB} KB gzip, ` +
        `CSS ${totalCss.toFixed(1)}/${MAX_TOTAL_CSS_KB} KB gzip, ` +
        `max chunk ${MAX_CHUNK_KB} KB`
);
process.exit(failed ? 1 : 0);
