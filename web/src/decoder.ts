// The WebAssembly ffmpeg (decoder/pn-decode.c): a whole file's bytes in, 16 kHz
// mono 16-bit samples and its tags out.

export type DecoderModule = {
  HEAP16: Int16Array
  HEAPU8: Uint8Array
  UTF8ToString(pointer: number): string
  _pn_alloc(size: number): number
  _pn_free(pointer: number): void
  _pn_decode(data: number, size: number): number
  _pn_samples(): number
  _pn_sample_count(): number
  _pn_error(): number
  _pn_tag(index: number): number
  _pn_reset(): void
}

export function decodeWith(wasm: DecoderModule, bytes: Uint8Array) {
  const at = wasm._pn_alloc(bytes.length)
  if (!at) throw new Error('Not enough memory for this file')
  try {
    wasm.HEAPU8.set(bytes, at)
    if (wasm._pn_decode(at, bytes.length) !== 0) throw new Error(wasm.UTF8ToString(wasm._pn_error()))
    // Read the heap afresh: it may have grown while decoding.
    const start = wasm._pn_samples() >> 1
    const pcm = wasm.HEAP16.slice(start, start + wasm._pn_sample_count())
    const tag = (i: number) => wasm.UTF8ToString(wasm._pn_tag(i))
    return { pcm, tags: { artist: tag(0), title: tag(1), label: tag(2) } }
  } finally {
    wasm._pn_free(at)
    wasm._pn_reset()
  }
}
