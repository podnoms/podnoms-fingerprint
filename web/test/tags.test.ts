import { describe as group, expect, it } from 'bun:test'
import { describe, nameOf, splitName } from '../src/tags'

group('names, as tags.py takes them', () => {
  it('drops folders and the extension, and reads underscores and escapes', () => {
    expect(nameOf('Crates/House/Moodymann_-_Shades_Of_Jae.mp3')).toBe('Moodymann - Shades Of Jae')
    expect(nameOf('Ten%20Walls%20-%20Walking.flac')).toBe('Ten Walls - Walking')
    expect(nameOf('100%_Pure.mp3')).toBe('100% Pure')
  })

  it('splits "Artist - Title", or one hyphen', () => {
    expect(splitName('Moodymann - Shades Of Jae')).toEqual({ artist: 'Moodymann', title: 'Shades Of Jae' })
    expect(splitName('Moodymann-Shades')).toEqual({ artist: 'Moodymann', title: 'Shades' })
    expect(splitName('A-B-C')).toEqual({ artist: null, title: 'A-B-C' })
    expect(splitName('Untitled')).toEqual({ artist: null, title: 'Untitled' })
    expect(splitName(' - Title')).toEqual({ artist: null, title: ' - Title' })
  })

  it('prefers the tags when there is a title', () => {
    expect(describe('x.mp3', { artist: ' A ', title: 'T', label: '' })).toEqual({ artist: 'A', title: 'T', label: null })
    expect(describe('B - S.mp3', { artist: 'Ignored', title: '  ', label: 'L' })).toEqual({ artist: 'B', title: 'S', label: null })
  })
})
