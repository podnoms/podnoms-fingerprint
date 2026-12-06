// The browser's whole pipeline against Java Panako, format by format: each
// fixture decoded by the WebAssembly ffmpeg and fingerprinted by the port,
// against the prints the image's `prints` command made of the same file.
import { describe, expect, it } from 'bun:test'
import { decodeWith } from '../src/decoder'
import { fingerprintSamples, samplesFromS16, tdbLines } from '../src/panako'
import { describe as describeTags } from '../src/tags'
import { bytesOf, idOf, java, load, sharedWith } from './helpers'

const formats = ['piece.flac', 'piece.mp3', 'piece-aac.m4a', 'piece-alac.m4a', 'piece.aiff', 'piece.wav', 'piece.ogg', 'piece.wma']

describe('the decoder', async () => {
  const decoder = await load('decoder')
  const gaborator = await load('gaborator')

  for (const name of formats) {
    it(`fingerprints ${name} as the server does`, async () => {
      const bytes = bytesOf(name)
      const id = await idOf(bytes)
      const { track, prints: theirs } = java(id)
      const { pcm, tags } = decodeWith(decoder, bytes)
      const { prints, duration } = fingerprintSamples(gaborator, samplesFromS16(pcm))
      expect(sharedWith(tdbLines(prints, id), theirs)).toBeGreaterThan(0.99)
      expect(Math.round(duration * 10) / 10).toBe(track.duration)
      // The service cleans tags when it loads them; these are already clean.
      expect(describeTags(name, tags)).toEqual({ artist: track.artist, title: track.title, label: track.label })
    })
  }

  it('says why it can’t read something', () => {
    expect(() => decodeWith(decoder, new TextEncoder().encode('not audio at all'.repeat(100)))).toThrow()
  })
})
