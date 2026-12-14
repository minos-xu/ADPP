import { cpSync, mkdirSync } from "node:fs"
import { createRequire } from "node:module"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const require = createRequire(import.meta.url)
const pdfjs = dirname(require.resolve("pdfjs-dist/package.json"))
const output = fileURLToPath(new URL("../public/pdfjs-assets", import.meta.url))
mkdirSync(output, { recursive: true })
for (const directory of ["cmaps", "standard_fonts", "wasm"]) {
  cpSync(join(pdfjs, directory), join(output, directory), { recursive: true })
}
