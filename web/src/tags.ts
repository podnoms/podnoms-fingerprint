// A track's artist and title when its file has no title tag, from its name, as
// server/tags.py does for the `prints` command: "Artist - Title", or
// "Artist-Title" when there's only the one hyphen; otherwise all title. Only
// what this gives is sent, never the file's name. The service cleans what it's
// sent (entities, escapes, mis-decoded UTF-8) when it loads the prints.

// The name without its folder or extension, underscores as spaces, with URL
// escapes undone (tags.py's clean does them before splitting).
export function nameOf(fileName: string) {
  const base = fileName.split(/[\\/]/).pop() ?? fileName
  const dot = base.lastIndexOf('.')
  let name = (dot > 0 ? base.slice(0, dot) : base).replace(/_/g, ' ')
  if (/%[0-9A-Fa-f]{2}/.test(name)) {
    try {
      name = decodeURIComponent(name)
    } catch {
      // Not a whole escape sequence: kept as it is.
    }
  }
  return name.replace(/\s+/g, ' ').trim() || base
}

export function splitName(name: string): { artist: string | null; title: string } {
  let at = name.indexOf(' - ')
  let width = 3
  if (at < 0 && name.split('-').length === 2) {
    at = name.indexOf('-')
    width = 1
  }
  if (at < 0) return { artist: null, title: name }
  const artist = name.slice(0, at)
  const title = name.slice(at + width)
  return artist.trim() && title.trim() ? { artist, title } : { artist: null, title: name }
}

// The file's tags if it has a title, otherwise what its name gives.
export function describe(fileName: string, tags: { artist: string; title: string; label: string }) {
  const blank = (text: string) => (text.trim() ? text.trim() : null)
  if (blank(tags.title)) return { artist: blank(tags.artist), title: tags.title.trim(), label: blank(tags.label) }
  return { ...splitName(nameOf(fileName)), label: null }
}
