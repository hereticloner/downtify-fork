// Renders the search row once, so a missing import or a broken setup
// (e.g. a composable used without being imported) fails the suite
// instead of only the browser.
import { describe, expect, it, vi } from 'vitest'
import { createSSRApp, h, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'

vi.hoisted(() => {
  globalThis.localStorage = {
    getItem: () => null,
    setItem: () => {},
    removeItem: () => {},
  }
})

vi.mock('/src/model/songPlay', () => ({
  useSongPlay: () => ({
    track: ref(null),
    isCurrent: ref(false),
    previewActive: ref(false),
    previewPlaying: ref(false),
    previewLoading: ref(false),
    playable: ref(true),
    playLabel: ref('Play'),
    progress: ref(0),
    toggle: vi.fn(),
    ensurePlaying: vi.fn(),
  }),
}))

vi.mock('/src/model/player', () => ({
  usePlayer: () => ({ toggle: vi.fn(), isPlaying: ref(true) }),
}))

vi.mock('/src/components/search/DownloadState.vue', () => ({
  default: { render: () => h('span', 'download') },
}))

import SongRow from '../components/search/SongRow.vue'

describe('SongRow', () => {
  it('renders a search result with the play cell', async () => {
    const song = {
      name: 'Believe',
      artists: ['Cher'],
      album_name: 'Believe',
      duration: 224,
    }
    const app = createSSRApp({
      render: () => h(SongRow, { song, index: 0, songs: [song] }),
    })
    const html = await renderToString(app)
    expect(html).toContain('Believe')
    expect(html).toContain('Cher')
  })
})
