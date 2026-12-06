import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileId } from '../src/panako'

const dist = join(import.meta.dir, '../dist/wasm')

export const fixture = (name: string) => join(import.meta.dir, 'fixtures', name)

// The built WebAssembly (./build.sh), as the worker loads it.
export async function load(name: 'gaborator' | 'decoder') {
  const { default: create } = await import(join(dist, `${name}.mjs`))
  return create()
}

export const bytesOf = (name: string) => new Uint8Array(readFileSync(fixture(name)))

export const idOf = (bytes: Uint8Array) =>
  fileId(bytes.length, async (offset, length) => bytes.subarray(offset, offset + length))

// Java Panako's prints of a fixture, and what its manifest says of it.
export function java(id: number) {
  const manifest = JSON.parse(readFileSync(fixture('java/manifest.json'), 'utf8'))
  const track = manifest.tracks.find((t: { id: number }) => t.id === id)
  const prints = new Set(
    readFileSync(fixture(`java/${id}.tdb`), 'utf8')
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean),
  )
  return { track, prints }
}

// The share of Java's prints that these are too. Java's own prints vary a
// little from run to run (see spike/browser/NOTES.md), so tests ask for 99%.
export const sharedWith = (ours: Iterable<string>, theirs: Set<string>) => {
  const mine = new Set([...ours].map((l) => l.trim()))
  return [...mine].filter((line) => theirs.has(line)).length / theirs.size
}
