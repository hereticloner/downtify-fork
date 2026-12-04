import { beforeEach, describe, expect, it, vi } from 'vitest'

function storage(initial = null) {
  const items = new Map()
  if (initial) items.set('downtify-recent-tracks', initial)
  return {
    getItem: (key) => items.get(key) ?? null,
    setItem: (key, value) => items.set(key, value),
    removeItem: (key) => items.delete(key),
  }
}

const stream = (videoId, title = videoId) => ({
  file: '',
  stream: true,
  video_id: videoId,
  title,
  artist: 'Artist',
  duration: 200,
  url: 'https://expiring.example/url',
})

async function load() {
  return import('../model/recentTracks.js')
}

describe('recentTracks', () => {
  beforeEach(() => {
    vi.resetModules()
    globalThis.localStorage = storage()
  })

  it('keeps the newest first and moves a repeated track up', async () => {
    const { remember, useRecentTracks } = await load()
    remember(stream('a'))
    remember(stream('b'))
    remember(stream('a'))
    expect(useRecentTracks().recent.value.map((t) => t.video_id)).toEqual([
      'a',
      'b',
    ])
  })

  it('caps the shelf at twelve', async () => {
    const { remember, useRecentTracks } = await load()
    for (let i = 0; i < 15; i++) remember(stream(`v${i}`))
    expect(useRecentTracks().recent.value).toHaveLength(12)
    expect(useRecentTracks().recent.value[0].video_id).toBe('v14')
  })

  it('ignores a track that cannot be replayed', async () => {
    const { remember, useRecentTracks } = await load()
    remember({ title: 'Nowhere', url: '/api/stream/proxy?video_id=x' })
    expect(useRecentTracks().recent.value).toEqual([])
  })

  it('never stores an expiring stream url', async () => {
    const { remember, useRecentTracks } = await load()
    remember(stream('a'))
    expect(useRecentTracks().recent.value[0].url).toBeUndefined()
  })

  it('replays from local storage after a reload', async () => {
    const first = await load()
    first.remember(stream('a'))
    const persisted = globalThis.localStorage.getItem('downtify-recent-tracks')
    vi.resetModules()
    globalThis.localStorage = storage(persisted)
    const second = await load()
    expect(second.useRecentTracks().recent.value[0].video_id).toBe('a')
  })

  it('clears the shelf', async () => {
    const { remember, useRecentTracks } = await load()
    remember(stream('a'))
    useRecentTracks().clear()
    expect(useRecentTracks().recent.value).toEqual([])
  })
})
