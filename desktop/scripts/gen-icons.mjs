/**
 * Generate the app icon rasters from the candlestick design.
 *
 *   pnpm gen-icons
 *
 * Source of truth for the design is `renderer/public/favicon.svg` (the document
 * favicon, used as-is by the renderer). This script re-expresses that same
 * geometry as integer-snapped rectangles so the raster sizes Windows/Linux
 * packaging needs come out crisp at 16px instead of blurred by an SVG
 * rasteriser. Outputs:
 *
 *   resources/icon.png   512x512 — electron-builder mac/linux icon + the
 *                        BrowserWindow icon (dev taskbar / Linux title bar).
 *   resources/icon.ico   16/24/32/48/64 (BMP entries) + 128/256 (PNG entries)
 *                        — electron-builder `win.icon`, NSIS + exe icon.
 *
 * Written in pure Node (zlib for PNG, hand-rolled ICO container) to avoid
 * adding an image-processing dependency for a one-asset pipeline. Keep the
 * geometry below in sync with favicon.svg if the design changes.
 */
import { deflateSync } from 'node:zlib'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const RESOURCES_DIR = resolve(__dirname, '..', 'resources')

const BG = [0x0e, 0x17, 0x26]
const UP = [0x22, 0xc5, 0x5e]
const DOWN = [0xef, 0x44, 0x44]

const CORNER_RADIUS = 12 / 64

/**
 * Candles in the 64-unit design space: [x, y, w, h, colour].
 *
 * `full` mirrors favicon.svg exactly. `compact` drops the middle candle and
 * fattens the remaining two — at 32px and below a 10-unit body scales to 5px or
 * less and three of them read as bars, not candles, so the small ICO entries
 * carry two chunky ones instead.
 */
const FULL = [
  [14, 26, 2, 30, DOWN],
  [10, 31, 10, 18, DOWN],
  [31, 18, 2, 28, UP],
  [27, 22, 10, 18, UP],
  [48, 7, 2, 29, UP],
  [44, 11, 10, 19, UP],
]

const COMPACT = [
  [18, 24, 4, 32, DOWN],
  [12, 30, 16, 20, DOWN],
  [42, 8, 4, 32, UP],
  [36, 14, 16, 20, UP],
]

/** Coverage of pixel (px, py) by a rounded rect of side `size`, 4x4 sampled. */
function cornerCoverage(px, py, size, radius) {
  let hits = 0
  for (let sy = 0; sy < 4; sy++) {
    for (let sx = 0; sx < 4; sx++) {
      const x = px + (sx + 0.5) / 4
      const y = py + (sy + 0.5) / 4
      const cx = x < radius ? radius : x > size - radius ? size - radius : x
      const cy = y < radius ? radius : y > size - radius ? size - radius : y
      const dx = x - cx
      const dy = y - cy
      if (dx * dx + dy * dy <= radius * radius) hits++
    }
  }
  return hits / 16
}

/** Render the icon at `size` into a straight-alpha RGBA buffer. */
function render(size) {
  const radius = Math.max(1, Math.round(size * CORNER_RADIUS))
  const rgba = new Uint8Array(size * size * 4)

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      // Only the four corner boxes need coverage sampling; the rest is solid.
      const inCornerBox = (x < radius || x >= size - radius) && (y < radius || y >= size - radius)
      const alpha = inCornerBox ? cornerCoverage(x, y, size, radius) : 1
      if (alpha <= 0) continue
      const i = (y * size + x) * 4
      rgba[i] = BG[0]
      rgba[i + 1] = BG[1]
      rgba[i + 2] = BG[2]
      rgba[i + 3] = Math.round(alpha * 255)
    }
  }

  const scale = size / 64
  const candles = size >= 48 ? FULL : COMPACT
  for (const [cx, cy, cw, ch, colour] of candles) {
    // Snap to the pixel grid so edges stay hard, and never let a wick vanish.
    const x0 = Math.round(cx * scale)
    const y0 = Math.round(cy * scale)
    const x1 = Math.max(x0 + 1, Math.round((cx + cw) * scale))
    const y1 = Math.max(y0 + 1, Math.round((cy + ch) * scale))
    for (let y = y0; y < Math.min(y1, size); y++) {
      for (let x = x0; x < Math.min(x1, size); x++) {
        const i = (y * size + x) * 4
        rgba[i] = colour[0]
        rgba[i + 1] = colour[1]
        rgba[i + 2] = colour[2]
        rgba[i + 3] = 255
      }
    }
  }

  return rgba
}

// --- PNG ------------------------------------------------------------------

const CRC_TABLE = (() => {
  const table = new Int32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    table[n] = c
  }
  return table
})()

function crc32(buf) {
  let c = 0xffffffff
  for (const byte of buf) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

function chunk(type, data) {
  const length = Buffer.alloc(4)
  length.writeUInt32BE(data.length)
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data])
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(body))
  return Buffer.concat([length, body, crc])
}

function encodePng(rgba, size) {
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(size, 0)
  ihdr.writeUInt32BE(size, 4)
  ihdr[8] = 8 // bit depth
  ihdr[9] = 6 // colour type: truecolour + alpha
  // 10-12: compression, filter, interlace — all 0.

  const raw = Buffer.alloc(size * (size * 4 + 1))
  for (let y = 0; y < size; y++) {
    raw[y * (size * 4 + 1)] = 0 // filter: none
    Buffer.from(rgba.buffer, y * size * 4, size * 4).copy(raw, y * (size * 4 + 1) + 1)
  }

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

// --- ICO ------------------------------------------------------------------

/** A 32bpp BGRA DIB entry: BITMAPINFOHEADER, bottom-up pixels, empty AND mask. */
function encodeDib(rgba, size) {
  const header = Buffer.alloc(40)
  header.writeUInt32LE(40, 0)
  header.writeInt32LE(size, 4)
  header.writeInt32LE(size * 2, 8) // colour data + mask, per the ICO quirk
  header.writeUInt16LE(1, 12) // planes
  header.writeUInt16LE(32, 14) // bit count

  const pixels = Buffer.alloc(size * size * 4)
  for (let y = 0; y < size; y++) {
    const src = (size - 1 - y) * size * 4 // bottom-up
    for (let x = 0; x < size; x++) {
      const i = src + x * 4
      const o = (y * size + x) * 4
      pixels[o] = rgba[i + 2]
      pixels[o + 1] = rgba[i + 1]
      pixels[o + 2] = rgba[i]
      pixels[o + 3] = rgba[i + 3]
    }
  }

  // 1bpp AND mask, rows padded to 4 bytes. Zeroed: alpha already carries it.
  const maskStride = Math.ceil(size / 32) * 4
  return Buffer.concat([header, pixels, Buffer.alloc(maskStride * size)])
}

function encodeIco(entries) {
  const dir = Buffer.alloc(6 + entries.length * 16)
  dir.writeUInt16LE(0, 0)
  dir.writeUInt16LE(1, 2) // type: icon
  dir.writeUInt16LE(entries.length, 4)

  let offset = dir.length
  entries.forEach((entry, n) => {
    const at = 6 + n * 16
    dir[at] = entry.size >= 256 ? 0 : entry.size
    dir[at + 1] = entry.size >= 256 ? 0 : entry.size
    dir.writeUInt16LE(1, at + 4) // planes
    dir.writeUInt16LE(32, at + 6) // bit count
    dir.writeUInt32LE(entry.data.length, at + 8)
    dir.writeUInt32LE(offset, at + 12)
    offset += entry.data.length
  })

  return Buffer.concat([dir, ...entries.map((e) => e.data)])
}

// --- main -----------------------------------------------------------------

mkdirSync(RESOURCES_DIR, { recursive: true })

const icoEntries = [16, 24, 32, 48, 64, 128, 256].map((size) => {
  const rgba = render(size)
  // Windows expects DIB entries for the small sizes and tolerates PNG for the
  // large ones, which is where the size saving actually matters.
  return { size, data: size >= 128 ? encodePng(rgba, size) : encodeDib(rgba, size) }
})

const icoPath = join(RESOURCES_DIR, 'icon.ico')
writeFileSync(icoPath, encodeIco(icoEntries))
console.log(`wrote ${icoPath} (${icoEntries.map((e) => e.size).join(', ')})`)

const pngPath = join(RESOURCES_DIR, 'icon.png')
writeFileSync(pngPath, encodePng(render(512), 512))
console.log(`wrote ${pngPath} (512)`)
