// Panako's fingerprints (vendor/panako, strategy/panako): event points picked
// from Gaborator's spectrum with max filters, combined in threes and hashed.
// Ported line for line from PanakoEventPointProcessor, LemireMinMaxFilter,
// PanakoFingerprint and FileUtils, keeping Java's float32 arithmetic.
import { Gaborator, type GaboratorModule } from './gaborator'

// Panako's settings (util/Key.java).
export const config = {
  sampleRate: 16000,
  blockSize: 8192,
  bandsPerOctave: 85,
  minFrequency: 110,
  maxFrequency: 7040,
  refFrequency: 440,
  timeResolution: 128,
  freqMaxFilterSize: 103,
  timeMaxFilterSize: 25,
  fpMinFreqDist: 1,
  fpMaxFreqDist: 128,
  fpMinTimeDist: 2,
  fpMaxTimeDist: 33,
}

const f32 = Math.fround

// LemireMinMaxFilter's maxFilter, with clamped edges, sized as Panako sizes it
// (for fftSize/2 values, more than Gaborator gives: the rest stays zero).
class MaxFilter {
  private readonly data: Float32Array
  private readonly fifo: Int32Array
  constructor(
    private readonly windowSize: number,
    dataLength: number,
  ) {
    this.data = new Float32Array(dataLength + windowSize - 1)
    this.fifo = new Int32Array(this.data.length + 1)
  }

  maxFilter(input: Float32Array, out: Float32Array) {
    const w = this.windowSize
    const half = w >> 1
    const a = this.data
    a.set(input, half)
    a.fill(input[0]!, 0, half)
    a.fill(input[input.length - 1]!, a.length - half, a.length)
    // A deque of indices: [head, tail).
    const q = this.fifo
    let head = 0
    let tail = 0
    q[tail++] = 0
    for (let i = 1; i < w; ++i) {
      if (a[i]! > a[i - 1]!) {
        tail--
        while (tail > head) {
          if (a[i]! <= a[q[tail - 1]!]!) break
          tail--
        }
      }
      q[tail++] = i
    }
    for (let i = w; i < a.length; ++i) {
      out[i - w] = a[q[head]!]!
      if (a[i]! > a[i - 1]!) {
        tail--
        while (tail > head) {
          if (a[i]! <= a[q[tail - 1]!]!) break
          tail--
        }
      }
      q[tail++] = i
      if (i === w + q[head]!) head++
    }
    out[a.length - w] = a[q[head]!]!
  }
}

export type EventPoint = { t: number; f: number; m: number }
export type Fingerprint = { t1: number; f1: number; hash: number; t3: number }

// PanakoEventPointProcessor, fed whole blocks of samples.
export class EventPointProcessor {
  private readonly gaborator: Gaborator
  readonly eventPoints: EventPoint[] = []

  constructor(wasm: GaboratorModule) {
    const c = config
    this.gaborator = new Gaborator(wasm, c.blockSize, c.sampleRate, c.bandsPerOctave, c.minFrequency, c.maxFrequency, c.refFrequency, c.timeResolution)
  }

  process(block: Float32Array) {
    this.gaborator.process(block)
  }

  // Gaborator's latency in samples.
  get latency() {
    return this.gaborator.latency
  }

  finish(): EventPoint[] {
    this.gaborator.finish()
    const fftHalf = config.blockSize / 2
    const window = config.timeMaxFilterSize
    const maxMagnitudes = Array.from({ length: window }, () => new Float32Array(fftHalf))
    const previousMax = new Map<number, Float32Array>()
    const previous = new Map<number, Float32Array>()
    const vertical = new MaxFilter(config.freqMaxFilterSize, fftHalf)
    let index = 0
    let frame = 0
    for (const current of this.gaborator.fixed) {
      previous.set(frame, current)
      vertical.maxFilter(current, maxMagnitudes[index]!)
      previousMax.set(frame, maxMagnitudes[index]!)
      if (previousMax.size === window) {
        const t = frame - (window >> 1)
        const maxFrame = previousMax.get(t)!
        const magnitudes = previous.get(t)!
        const start = t - (window >> 1)
        const stop = t + (window >> 1)
        for (let f = 2; f < magnitudes.length - 1; f++) {
          const currentVal = magnitudes[f]!
          if (maxFrame[f] !== currentVal) continue
          // horizontalFilter(f)
          let horizontal = -1000
          for (let i = start; i < stop; i++) horizontal = Math.max(horizontal, previousMax.get(i)![f]!)
          if (currentVal === horizontal && currentVal !== 0) {
            const before = previous.get(t - 1)!
            const after = previous.get(t + 1)!
            const terms = [
              magnitudes[f]!, before[f]!, after[f]!,
              magnitudes[f + 1]!, before[f + 1]!, after[f + 1]!,
              magnitudes[f - 1]!, before[f - 1]!, after[f - 1]!,
            ]
            let total = 0
            for (const term of terms) total = f32(total + term)
            this.eventPoints.push({ t, f, m: total })
          }
        }
        previousMax.delete(frame - window + 1)
        previous.delete(frame - window + 1)
      }
      index = (index + 1) % window
      frame++
    }
    return this.eventPoints
  }
}

// PanakoFingerprint.hash(): fits in 34 bits, so a plain number holds it.
export function hashOf(t1: number, f1: number, m1: number, t2: number, f2: number, m2: number, t3: number, f3: number, m3: number) {
  const f1LargerThanF2 = f1 > f2 ? 1 : 0
  const f2LargerThanF3 = f2 > f3 ? 1 : 0
  const f3LargerThanF1 = f3 > f1 ? 1 : 0
  const m1LargerThanM2 = m1 > m2 ? 1 : 0
  const m2LargerThanM3 = m2 > m3 ? 1 : 0
  const m3LargerThanM1 = m3 > m1 ? 1 : 0
  const dt1t2LargerThant3t2 = t2 - t1 > t3 - t2 ? 1 : 0
  const df1f2LargerThanf3f2 = Math.abs(f2 - f1) > Math.abs(f3 - f2) ? 1 : 0
  const f1Range = f1 >> 5
  const df2f1 = Math.abs(f2 - f1) >> 2
  const df3f2 = Math.abs(f3 - f2) >> 2
  const ratioT = Math.trunc(f32(f32((t2 - t1) / (t3 - t1)) * 64))
  return (
    (ratioT & 63) +
    f1LargerThanF2 * 2 ** 6 +
    f2LargerThanF3 * 2 ** 7 +
    f3LargerThanF1 * 2 ** 8 +
    m1LargerThanM2 * 2 ** 9 +
    m2LargerThanM3 * 2 ** 10 +
    m3LargerThanM1 * 2 ** 11 +
    dt1t2LargerThant3t2 * 2 ** 12 +
    df1f2LargerThanf3f2 * 2 ** 13 +
    (f1Range & 255) * 2 ** 14 +
    (df2f1 & 63) * 2 ** 22 +
    (df3f2 & 63) * 2 ** 28
  )
}

// packEventPointsIntoFingerprints
export function fingerprints(points: EventPoint[]): Fingerprint[] {
  const c = config
  const out: Fingerprint[] = []
  for (let i = 0; i < points.length; i++) {
    const p1 = points[i]!
    for (let j = i + 1; j < points.length; j++) {
      const p2 = points[j]!
      let fDiff = Math.abs(p1.f - p2.f)
      let tDiff = p2.t - p1.t
      if (tDiff > c.fpMaxTimeDist) break
      if (tDiff < c.fpMinTimeDist) continue
      if (fDiff < c.fpMinFreqDist) continue
      if (fDiff > c.fpMaxFreqDist) continue
      for (let k = j + 1; k < points.length; k++) {
        const p3 = points[k]!
        fDiff = Math.abs(p2.f - p3.f)
        tDiff = p3.t - p2.t
        if (tDiff > c.fpMaxTimeDist) break
        if (tDiff < c.fpMinTimeDist) continue
        if (fDiff < c.fpMinFreqDist) continue
        if (fDiff > c.fpMaxFreqDist) continue
        out.push({ t1: p1.t, f1: p1.f, t3: p3.t, hash: hashOf(p1.t, p1.f, p1.m, p2.t, p2.f, p2.m, p3.t, p3.f, p3.m) })
      }
    }
  }
  return out
}

// TarsosDSP's 16-bit little-endian conversion: short × (1/32767), in float32.
const scale = f32(1 / 32767)
export function samplesFromS16(pcm: Int16Array): Float32Array {
  const out = new Float32Array(pcm.length)
  for (let i = 0; i < pcm.length; i++) out[i] = f32(pcm[i]! * scale)
  return out
}

// Fingerprints 16 kHz mono samples as Panako does: whole blocks, the last
// zero-padded. Returns the prints and the duration Panako records.
export function fingerprintSamples(wasm: GaboratorModule, samples: Float32Array) {
  const processor = new EventPointProcessor(wasm)
  const size = config.blockSize
  for (let offset = 0; offset < samples.length; offset += size) {
    const block = new Float32Array(size)
    block.set(samples.subarray(offset, Math.min(offset + size, samples.length)))
    processor.process(block)
  }
  const latency = processor.latency
  const points = processor.finish()
  const prints = fingerprints(points)
  const last = prints[prints.length - 1]
  // PanakoStrategy.blocksToSeconds: steps to seconds, plus Gaborator's latency.
  const duration = last
    ? f32(f32(last.t3 * f32(config.timeResolution / config.sampleRate)) + f32(latency / config.sampleRate))
    : 0
  return { points, prints, duration }
}

// FileUtils.getIdentifier: MurmurHash3 (x86, 32-bit) of 64 KB from the middle
// of the file, as Panako names a track. `read(offset, length)` gives its bytes.
export async function fileId(size: number, read: (offset: number, length: number) => Promise<Uint8Array>) {
  const block = 8 * 1024
  const offset = Math.floor(Math.floor(size / 2) / block) * block
  const data = await read(offset, block * 8)
  const hash = murmur3(data, 0)
  // Panako falls back to the path's hashCode when the hash is 0; ignored here.
  return Math.trunc(Math.floor(0x7fffffff / 2) + Math.trunc(hash / 2))
}

export function murmur3(data: Uint8Array, seed: number) {
  const c1 = 0xcc9e2d51
  const c2 = 0x1b873593
  let h1 = seed | 0
  const roundedEnd = data.length & ~3
  for (let i = 0; i < roundedEnd; i += 4) {
    let k1 = data[i]! | (data[i + 1]! << 8) | (data[i + 2]! << 16) | (data[i + 3]! << 24)
    k1 = Math.imul(k1, c1)
    k1 = (k1 << 15) | (k1 >>> 17)
    k1 = Math.imul(k1, c2)
    h1 ^= k1
    h1 = (h1 << 13) | (h1 >>> 19)
    h1 = (Math.imul(h1, 5) + 0xe6546b64) | 0
  }
  let k1 = 0
  switch (data.length & 3) {
    case 3:
      k1 = data[roundedEnd + 2]! << 16
    // falls through
    case 2:
      k1 |= data[roundedEnd + 1]! << 8
    // falls through
    case 1:
      k1 |= data[roundedEnd]!
      k1 = Math.imul(k1, c1)
      k1 = (k1 << 15) | (k1 >>> 17)
      k1 = Math.imul(k1, c2)
      h1 ^= k1
  }
  h1 ^= data.length
  h1 ^= h1 >>> 16
  h1 = Math.imul(h1, 0x85ebca6b)
  h1 ^= h1 >>> 13
  h1 = Math.imul(h1, 0xc2b2ae35)
  h1 ^= h1 >>> 16
  return h1 | 0
}

// A prints file's lines for one track, as Panako's FILE storage writes them.
export const tdbLines = (prints: Fingerprint[], id: number) => prints.map((p) => `${p.hash} ${id} ${p.t1} ${p.f1} `)
