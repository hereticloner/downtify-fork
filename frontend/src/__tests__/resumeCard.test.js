import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { describe, expect, it } from 'vitest'

import ResumeCard from '/src/components/library/ResumeCard.vue'

// i18n reads localStorage at import time; SSR needs a minimal shim.
globalThis.localStorage = {
  getItem: () => null,
  setItem: () => {},
}

function item(track) {
  return { track, position: 30, duration: 213, device_id: 'web' }
}

async function render(track) {
  const app = createSSRApp({
    render: () => h(ResumeCard, { item: item(track) }),
  })
  return renderToString(app)
}

describe('ResumeCard artwork', () => {
  it('reads the cover from the stored file when the track has none', async () => {
    const html = await render({
      title: 'Red Skies',
      artist: 'Dylan Gers',
      album: 'Red Skies',
      file: 'Dylan Gers/Red Skies/x.mp3',
    })

    expect(html).toContain('/cover?file=Dylan%20Gers%2FRed%20Skies%2Fx.mp3')
  })

  it('prefers an explicit track cover', async () => {
    const html = await render({
      title: 'Red Skies',
      file: 'Dylan Gers/Red Skies/x.mp3',
      cover: '/cover?file=explicit.jpg',
    })

    expect(html).toContain('/cover?file=explicit.jpg')
    expect(html).not.toContain('Dylan%20Gers')
  })
})
