// The last tracks the player actually started, newest first - library
// tracks and streams alike, so something streamed once stays one tap
// away after it ends (streams are never written to the library).
import { ref } from 'vue'

const STORAGE_KEY = 'downtify-recent-tracks'
const LIMIT = 12
// What replaying an entry needs: a library file, or a video id to
// re-stream. `url` is deliberately absent - stream URLs expire.
const FIELDS = [
  'file',
  'stream',
  'video_id',
  'title',
  'artist',
  'album',
  'cover',
  'hasCover',
  'duration',
]

function read() {
  try {
    const list = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(list) ? list : []
  } catch {
    return []
  }
}

function persist(list) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list))
  } catch {
    // ignore
  }
}

function entryId(track) {
  if (track?.file) return `file:${track.file}`
  if (track?.video_id) return `yt:${track.video_id}`
  return ''
}

const recent = ref(read())

/** Record a started player track once, newest first, capped. */
export function remember(track) {
  const id = entryId(track)
  if (!id) return
  const entry = { id }
  for (const field of FIELDS) {
    if (track[field] !== undefined) entry[field] = track[field]
  }
  const next = [entry, ...recent.value.filter((item) => item.id !== id)].slice(
    0,
    LIMIT
  )
  recent.value = next
  persist(next)
}

function clear() {
  recent.value = []
  persist([])
}

export function useRecentTracks() {
  return { recent, remember, clear }
}
