// JGaborator's Java side (vendor/jgaborator/src/main/java/be/ugent/jgaborator/JGaborator.java)
// over the WebAssembly build of its native part: Gaborator's constant-Q
// coefficients, gathered into one array of band magnitudes per time step.
// Ported line for line, float32 arithmetic included, so it gives what Java does.

// The Emscripten module (build/gaborator.mjs).
export type GaboratorModule = {
  HEAPF32: Float32Array
  _gab_create(blocksize: number, fs: number, bpo: number, fmin: number, fref: number, fmax: number, overlap: number, maxError: number): number
  _gab_latency(state: number): number
  _gab_band_count(state: number): number
  _gab_band_center(state: number, i: number): number
  _gab_analyse(state: number, block: number, blocksize: number): number
  _gab_output(state: number): number
  _gab_free(state: number): void
  _gab_alloc_floats(n: number): number
  _gab_free_floats(p: number): void
}

export class Gaborator {
  private readonly state: number
  private readonly input: number
  readonly latency: number
  private readonly firstBand: number
  readonly bands: number
  private readonly coefficients: Float32Array[]
  private mostRecentCoefficientIndex = 0
  // The coefficients that won't change any more, one array of bands per step.
  readonly fixed: Float32Array[] = []

  constructor(
    private readonly wasm: GaboratorModule,
    private readonly blocksize: number,
    sampleRate: number,
    bandsPerOctave: number,
    minFrequency: number,
    maxFrequency: number,
    referenceFrequency: number,
    private readonly stepSize: number,
  ) {
    // JGaborator's overlap (1.0) and minError (1e-5).
    this.state = wasm._gab_create(blocksize, sampleRate, bandsPerOctave, minFrequency, referenceFrequency, maxFrequency, 1.0, 1e-5)
    this.latency = wasm._gab_latency(this.state)
    const centres: number[] = []
    const count = wasm._gab_band_count(this.state)
    for (let i = 0; i < count; i++) centres.push(wasm._gab_band_center(this.state, i))
    this.bands = centres.filter((c) => c > 0).length
    this.firstBand = centres.findIndex((c) => c > 0)
    const size = Math.trunc((this.latency + 2 * blocksize) / stepSize)
    this.coefficients = Array.from({ length: size }, () => new Float32Array(this.bands))
    this.input = wasm._gab_alloc_floats(blocksize)
  }

  process(block: Float32Array) {
    const { wasm } = this
    wasm.HEAPF32.set(block, this.input >> 2)
    const n = wasm._gab_analyse(this.state, this.input, this.blocksize)
    // The heap may have grown during the call: read it afresh.
    const out = wasm.HEAPF32.subarray(wasm._gab_output(this.state) >> 2, (wasm._gab_output(this.state) >> 2) + n)
    const ring = this.coefficients
    for (let i = 0; i < n; i += 3) {
      const band = Math.trunc(out[i]!)
      const audioSample = Math.trunc(out[i + 1]!)
      const coefficient = out[i + 2]!
      const coefficientIndex = Math.trunc(audioSample / this.stepSize)
      const bandIndex = band - this.firstBand
      const circularIndex = coefficientIndex % ring.length
      if (coefficientIndex > 0 && bandIndex < ring[circularIndex]!.length) {
        if (coefficientIndex > this.mostRecentCoefficientIndex && coefficientIndex > ring.length) {
          this.mostRecentCoefficientIndex = coefficientIndex
          this.fixed.push(ring[circularIndex]!.slice())
          ring[circularIndex]!.fill(0)
        }
        const row = ring[circularIndex]!
        if (coefficient > row[bandIndex]!) row[bandIndex] = coefficient
      }
    }
  }

  // Frees the native side, as JGaborator's processingFinished does.
  finish() {
    this.wasm._gab_free(this.state)
    this.wasm._gab_free_floats(this.input)
  }
}
