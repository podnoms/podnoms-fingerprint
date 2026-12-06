// The browser's fingerprinter: a module Web Worker the platform's page runs
// several of. It's given the music's File objects and reads them itself, so
// audio never passes through the page, and sends back only IDs, prints and
// tags. The WebAssembly beside it (wasm/) is loaded from the same place.
//
//   {key, type: 'id', file}           -> {key, ok: true, id}
//   {key, type: 'print', file}        -> {key, ok: true, id, tdb, prints, duration, artist, title, label}
//   any failure                       -> {key, ok: false, error}
//
// `id` is Panako's ID for the file (a hash of 64 KB from its middle); `tdb` is
// its prints as a prints file's prints/<id>.tdb holds them.
import type { GaboratorModule } from './gaborator'
import { fileId, fingerprintSamples, samplesFromS16, tdbLines } from './panako'
import { decodeWith, type DecoderModule } from './decoder'
import { describe } from './tags'

type Job = { key: number; type: 'id' | 'print'; file: File }

// WebAssembly memory tops out at 4 GB, which has to hold the file and what
// it decodes to.
const maxFileBytes = 1.5 * 1024 ** 3

// Loaded on first use; a module that failed is made afresh for the next file.
const load = <T>(name: string) => {
  let module: Promise<T> | undefined
  return {
    get: () =>
      (module ??= import(/* @vite-ignore */ new URL(`./wasm/${name}.mjs`, import.meta.url).href).then(
        ({ default: create }) => create() as Promise<T>,
      )),
    reset: () => (module = undefined),
  }
}
const decoder = load<DecoderModule>('decoder')
const gaborator = load<GaboratorModule>('gaborator')

const idOf = (file: File) =>
  fileId(file.size, async (offset, length) => new Uint8Array(await file.slice(offset, offset + length).arrayBuffer()))

async function decode(file: File) {
  return decodeWith(await decoder.get(), new Uint8Array(await file.arrayBuffer()))
}

async function print(file: File) {
  if (file.size > maxFileBytes) throw new Error('Too big to fingerprint here')
  const id = await idOf(file)
  const { pcm, tags } = await decode(file)
  const { prints, duration } = fingerprintSamples(await gaborator.get(), samplesFromS16(pcm))
  if (prints.length === 0) throw new Error('Too short or too quiet to fingerprint')
  return {
    id,
    tdb: tdbLines(prints, id).join('\n') + '\n',
    prints: prints.length,
    duration: Math.round(duration * 10) / 10,
    ...describe(file.name, tags),
  }
}

self.onmessage = async (event: MessageEvent<Job>) => {
  const { key, type, file } = event.data
  try {
    const result = type === 'id' ? { id: await idOf(file) } : await print(file)
    self.postMessage({ key, ok: true, ...result })
  } catch (error) {
    // An abort inside WebAssembly leaves the module unusable.
    if (error instanceof WebAssembly.RuntimeError) {
      decoder.reset()
      gaborator.reset()
    }
    self.postMessage({ key, ok: false, error: error instanceof Error ? error.message : String(error) })
  }
}
