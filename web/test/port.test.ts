// The port against Java Panako, given the same samples: the fixture's FLAC as
// the image's ffmpeg decodes it for Panako (piece.s16), and the prints the
// image's `prints` command made of it. Needs dist/ (./build.sh) and the
// fixtures (test/make-fixtures.sh).
import { describe, expect, it } from 'bun:test'
import { readFileSync } from 'node:fs'
import { fingerprintSamples, samplesFromS16, tdbLines } from '../src/panako'
import { bytesOf, fixture, idOf, java, load, sharedWith } from './helpers'

describe('the port', async () => {
  const gaborator = await load('gaborator')
  const raw = readFileSync(fixture('piece.s16'))
  const samples = () => samplesFromS16(new Int16Array(raw.buffer, raw.byteOffset, raw.length >> 1))
  const id = await idOf(bytesOf('piece.flac'))

  it('names the file as Panako does', () => {
    expect(java(id).track).toBeDefined()
  })

  it('makes the prints Java makes from the same samples', () => {
    const { track, prints: theirs } = java(id)
    const { prints, duration } = fingerprintSamples(gaborator, samples())
    expect(sharedWith(tdbLines(prints, id), theirs)).toBeGreaterThan(0.99)
    expect(prints.length / theirs.size).toBeCloseTo(1, 1)
    expect(Math.round(duration * 10) / 10).toBe(track.duration)
  })

  it('gives the same prints every time', () => {
    const once = tdbLines(fingerprintSamples(gaborator, samples()).prints, 1).join('\n')
    expect(tdbLines(fingerprintSamples(gaborator, samples()).prints, 1).join('\n')).toBe(once)
  })
})
