import { describe, expect, it, vi } from 'vitest'

const { listeners, getQueue, jobs, downloadBatch } = vi.hoisted(() => {
  const jobs = Array.from({ length: 300 }, (_, i) => ({
    song: { song_id: `csv:${i}`, name: `Song ${i}`, artists: ['Artist'] },
    status: 'queued',
    progress: 0,
    message: '',
  }))
  return {
    jobs,
    listeners: [],
    getQueue: vi.fn(async () => ({ data: jobs })),
    downloadBatch: vi.fn(async () => ({ data: {} })),
  }
})

vi.mock('/src/model/api', () => ({
  default: {
    onUnauthorized: () => () => {},
    getAuthStatus: () =>
      Promise.resolve({ data: { signed_in: true, user: { role: 'admin' } } }),
    onMessage(fn) {
      listeners.push(fn)
      return () => {}
    },
    getQueue,
    downloadBatch,
    getSettings: () => Promise.resolve({ data: {} }),
    downloadFileURL: (name) => name,
  },
}))

import {
  syncQueueFromServer,
  useDownloadManager,
  useProgressTracker,
} from '../model/download'

describe('syncQueueFromServer', () => {
  it('bumps the queue version once for a few hundred jobs', async () => {
    await syncQueueFromServer()
    const { queueVersion, downloadQueue } = useProgressTracker()
    const before = queueVersion.value
    await syncQueueFromServer()
    expect(downloadQueue.value).toHaveLength(jobs.length)
    expect(queueVersion.value).toBe(before + 1)
  })

  it('reloads once when the server sends queue_reload', async () => {
    await syncQueueFromServer()
    const { queueVersion } = useProgressTracker()
    const before = queueVersion.value
    expect(listeners).toHaveLength(1)
    listeners[0]({ type: 'queue_reload' })
    await vi.waitFor(() => {
      expect(queueVersion.value).toBe(before + 1)
    })
  })
})

describe('playlist as album payload', () => {
  it('sends as_album only when requested', async () => {
    const manager = useDownloadManager()
    const songs = [
      { song_id: 'a', name: 'Song A', artists: ['Artist A'] },
      { song_id: 'b', name: 'Song B', artists: ['Artist B'] },
    ]
    await manager.fromSongs(songs, {
      playlistUrl: 'https://open.spotify.com/playlist/x',
      coverUrl: 'https://img/playlist.jpg',
      asAlbum: true,
    })
    expect(downloadBatch).toHaveBeenLastCalledWith(
      expect.objectContaining({
        as_album: true,
        cover_url: 'https://img/playlist.jpg',
      })
    )
    await manager.fromSongs(songs, {
      playlistUrl: 'https://open.spotify.com/playlist/x',
    })
    expect(downloadBatch.mock.lastCall[0]).not.toHaveProperty('as_album')
  })
})
