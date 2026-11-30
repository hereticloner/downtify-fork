import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { weekLabel } from '/src/lib/statsProfile'

// Library index state shared by every useLibrary() caller in this file. Tests
// mutate it in place to model which albums the background lookup discovered.
const libraryMock = vi.hoisted(() => ({
  albums: { value: [] },
  albumsComplete: { value: true },
  ensureAlbums: vi.fn(() => Promise.resolve()),
}))
const testRoot = join(dirname(fileURLToPath(import.meta.url)), '..')
const readView = (name) => readFileSync(join(testRoot, 'views', name), 'utf8')

// The views below reach the API/model layer; stub the pieces they touch so
// the SSR render stays in Node without a request or a socket.
vi.mock('/src/model/api', () => ({
  default: {
    onUnauthorized: () => () => {},
    onForbidden: () => () => {},
    getAuthStatus: () =>
      Promise.resolve({
        data: { signed_in: true, user: { role: 'admin', username: 'yeet' } },
      }),
    getSettings: () => Promise.resolve({ data: {} }),
    getQueue: () => Promise.resolve({ data: [] }),
    onMessage: () => () => {},
    getStats: () =>
      Promise.resolve({
        data: {
          library: { tracks: 7, playlists: 2, likes: 1 },
          downloads: { total: 3, last_30_days: 1, per_day: [] },
          playback: {
            total: 11,
            measured: {
              seconds: 3661,
              plays: 11,
              completions: 9,
              skips: 1,
              completion_rate: 0.8181,
              skip_rate: 0.0909,
            },
            top_tracks: [
              {
                summary: 'Artist - Track',
                artist: 'Artist',
                title: 'Track',
                album: 'Album',
                count: 11,
              },
            ],
            top_contexts: [],
            recent: [
              {
                at: '2026-11-25T21:15:00+00:00',
                date: '2026-11-25',
                summary: 'Artist - Track',
                artist: 'Artist',
                title: 'Track',
                album: 'Album',
                context: '',
                context_type: '',
                source: 'lastfm',
              },
            ],
            profile: {
              first_at: '2026-10-07T12:18:00+00:00',
              last_at: '2026-11-25T12:00:00Z',
              unique: { tracks: 8, artists: 4, albums: 5 },
              by_source: { downtify: 2, spotify: 0, lastfm: 9 },
              top_artists: [
                { artist: 'Artist', count: 11 },
                { artist: 'Second Artist', count: 3 },
              ],
              top_albums: [{ album: 'Album', artist: 'Artist', count: 11 }],
              weeks: [
                { start: '2026-10-31', end: '2026-11-06', count: 8 },
                { start: '2026-11-07', end: '2026-11-13', count: 6 },
                { start: '2026-11-14', end: '2026-11-20', count: 4 },
                { start: '2026-11-21', end: '2026-11-27', count: 2 },
              ],
            },
            period: {
              days: 0,
              range: 'all',
              total: 5,
              by_source: { downtify: 1, spotify: 0, lastfm: 4 },
            },
            unique: { tracks: 4, artists: 2, albums: 3 },
            track_time: {
              seconds: 3661,
              plays_with_duration: 5,
              plays_without_duration: 0,
            },
            lastfm: {
              loved_plays: 0,
              mbid_plays: 4,
              imported_plays: 3800,
              backfill: {
                done: false,
                oldest_at: '2026-10-11T21:46:08Z',
                newest_at: '2026-11-25T11:51:48Z',
              },
            },
            context_labels: {},
          },
          spotify: {
            recent: [
              {
                played_at: '2026-10-12T21:15:00+00:00',
                artist_name: 'The Night Owls',
                track_name: 'Do I Still Recall',
                album_name: 'Night Owls',
              },
            ],
            play_count: 12,
          },
        },
      }),
  },
}))
vi.mock('/src/model/library', () => ({
  useLibrary: () => ({
    playlists: { value: [] },
    tracks: { value: [] },
    albums: libraryMock.albums,
    albumsComplete: libraryMock.albumsComplete,
    ensureAlbums: libraryMock.ensureAlbums,
    loaded: { value: false },
    loading: { value: false },
    trackCount: { value: 0 },
    load: () => {},
  }),
}))
vi.mock('/src/model/ui', () => ({
  useUi: () => ({ toast: () => {}, confirm: async () => true }),
}))

// i18n reads localStorage at import time; the diff models read a few
// browser globals. A minimal shim keeps the SSR render in Node.
globalThis.localStorage = {
  getItem: () => null,
  setItem: () => {},
  removeItem: () => {},
}
globalThis.window = {
  location: {
    protocol: 'http:',
    host: 'localhost:8000',
    origin: 'http://localhost:8000',
  },
  matchMedia: () => ({ matches: false, addEventListener: () => {} }),
  innerWidth: 1200,
  innerHeight: 900,
  addEventListener: () => {},
  removeEventListener: () => {},
}
globalThis.document = {
  documentElement: { setAttribute: () => {}, style: {} },
  createElement: () => ({ style: {} }),
  querySelector: () => null,
  addEventListener: () => {},
  removeEventListener: () => {},
}

import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'
import PageHeader from '/src/components/library/PageHeader.vue'
import { useStats } from '/src/model/stats'
import { t } from '/src/i18n'

// Views reach `<router-link>`; a plain anchor keeps the SSR render happy.
async function render(component, props, slots) {
  const app = createSSRApp({ render: () => h(component, props, slots) })
  app.component('RouterLink', {
    props: { to: { type: [String, Object], default: null } },
    setup(props, { slots: inner }) {
      const route = props.to || {}
      const query = route.query || {}
      return () =>
        h(
          'a',
          {
            'data-route': String(route.name || ''),
            'data-artist': String(query.artist || ''),
            'data-title': String(query.title ?? query.name ?? ''),
          },
          inner.default ? inner.default() : []
        )
    },
  })
  const ctx = {}
  const html = await renderToString(app, ctx)
  return html + Object.values(ctx.teleports || {}).join('')
}

describe('PageHeader', () => {
  it('renders the title as the page heading, with the house typography', async () => {
    const html = await render(PageHeader, { title: 'Library' })
    expect(html).toMatch(/<h1[^>]*text-display[^>]*>Library<\/h1>/)
  })

  it('renders an optional subtitle under the title', async () => {
    const html = await render(PageHeader, {
      title: 'Library',
      subtitle: '12 tracks',
    })
    expect(html).toContain('12 tracks')
  })

  it('omits the subtitle when there is none', async () => {
    const html = await render(PageHeader, { title: 'Library' })
    expect(html).not.toContain('mt-1.5 text-sm text-muted')
  })

  it('renders the action slot next to the title', async () => {
    const html = await render(
      PageHeader,
      { title: 'Queue' },
      { default: () => h('button', { class: 'act' }, 'Clear all') }
    )
    expect(html).toContain('flex flex-wrap items-center gap-2')
    expect(html).toContain('Clear all')
  })

  it('omits the action row when the slot is empty', async () => {
    const html = await render(PageHeader, { title: 'Queue' })
    expect(html).not.toContain('flex flex-wrap items-center gap-2')
  })
})

// The page title has to come from PageHeader (not a hand-rolled <h1>), so
// the heading carries the shared `text-display` typography and the layout
// stays consistent across views.
function expectPageHeader(html, title) {
  expect(html).toMatch(/<h1[^>]*text-display[^>]*>/)
  expect(html).toContain(`>${title}</h1>`)
}

describe('StatsView', () => {
  afterEach(() => {
    try {
      useStats().days.value = 0
    } catch {
      // ignore
    }
  })
  it('renders the signed-in listener profile masthead', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { load } = useStats()
    await load()
    const html = await render(StatsView)
    expect(html).toMatch(/<h1[^>]*text-display[^>]*>yeet<\/h1>/)
    expect(html).toContain(t('stats.profileSubtitle'))
    expect(html).toContain(t('stats.allTime'))
  })

  it('splits a legacy summary-only top track in the masthead', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    stats.value.playback.top_tracks = [
      { summary: 'Legacy Artist - Legacy Track', count: 11 },
    ]

    const html = await render(StatsView)

    expect(html).toContain('Legacy Artist')
    expect(html).toContain('Legacy Track')
    expect(html).not.toContain('Legacy Artist - Legacy Track')
  })

  it('renders selected-period totals and canonical source ledger', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()

    const html = await render(StatsView)

    expect(stats.value.playback.total).toBe(11)
    expect(html).toMatch(/>5<\/div>/)
    expect(html).toMatch(/>4<\/div>/)
    expect(html).toMatch(/>8<\/div>/)
    expect(html).toMatch(/>5<\/div>/)
    expect(html).toContain(t('stats.totalPlays'))
    expect(html).toContain(t('stats.allTime'))
    expect(html).not.toMatch(/aria-checked="true"[^>]*aria-label="30 days"/)
    expect(html).toContain(t('stats.sourceDowntify'))
    expect(html).toContain(t('stats.sourceLastfm'))
    expect(html).not.toContain(t('stats.sourceSpotify'))
  })

  it('renders recent, top artists, top albums, top tracks and weekly report', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { load } = useStats()
    await load()

    const html = await render(StatsView)

    for (const key of [
      'stats.recentPlays',
      'stats.topArtists',
      'stats.topAlbums',
      'stats.topTracks',
      'stats.listeningReport',
      'stats.canonicalPlays',
      'stats.archiveScope',
      'stats.knownTrackTime',
      'stats.trackTimeHint',
      'stats.lastfmDetail',
    ]) {
      expect(html, key).toContain(t(key))
    }
    expect(html).toContain('Artist')
    expect(html).toContain('Track')
    expect(html).toContain('Album')
    expect(html).toContain(t('stats.hoursMinutes', { hours: 1, minutes: 1 }))
    expect(html).toContain(t('stats.trendWeekly'))
    expect(html).toContain('data-source="lastfm"')
    expect(html).not.toContain('data-source="spotify"')
    expect(html).toMatch(/data-play-count[^>]*>5</)
    expect(html).toContain(t('stats.trendFullHistory'))
  })

  it('renders only two source rows, with Downtify as the solid bar', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { load } = useStats()
    await load()

    const html = await render(StatsView)
    const source = readView('StatsView.vue')

    expect(source, 'sourceRows').toMatch(/\['downtify', 'lastfm'\]/)
    expect(source, 'solid bar').toMatch(
      /row\.source === 'downtify' \? 'bg-fg' : 'bg-surface-2'/
    )
    expect(html).not.toContain(t('stats.sourceSpotify'))
    expect(html).toContain(t('stats.sourceDowntify'))
    expect(html).toContain(t('stats.sourceLastfm'))
  })

  it('keeps one selected-period source ledger, without the sidebar card', () => {
    const source = readView('StatsView.vue')
    expect(source).not.toContain('periodSourceRows')
    expect(source).not.toMatch(/t\('stats\.periodSummary'/)
  })

  it('does not render hourly patterns, heatmap or legacy dashboard panels', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { load } = useStats()
    await load()

    const html = await render(StatsView)

    for (const key of [
      'stats.patterns',
      'stats.activityHeatmap',
      'stats.downloadsPerDay',
      'stats.spotifyRecent',
      'stats.topContexts',
      'stats.trend',
    ]) {
      expect(html, key).not.toContain(t(key))
    }
    expect(html).not.toContain('data-pattern-chart')
    expect(html).not.toContain('data-heatmap')
  })

  it('renders a truthful empty profile without invented rows', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, loading } = useStats()
    stats.value = {
      playback: {
        total: 0,
        top_tracks: [],
        recent: [],
        profile: {
          first_at: '',
          last_at: '',
          unique: { tracks: 0, artists: 0, albums: 0 },
          by_source: { downtify: 0, spotify: 0, lastfm: 0 },
          top_artists: [],
          top_albums: [],
          weeks: [
            { start: '2026-10-31', end: '2026-11-06', count: 0 },
            { start: '2026-11-07', end: '2026-11-13', count: 0 },
            { start: '2026-11-14', end: '2026-11-20', count: 0 },
            { start: '2026-11-21', end: '2026-11-27', count: 0 },
          ],
        },
        period: {
          days: 0,
          range: 'all',
          total: 0,
          by_source: { downtify: 0, spotify: 0, lastfm: 0 },
        },
        unique: { tracks: 0, artists: 0, albums: 0 },
        track_time: {
          seconds: 0,
          plays_with_duration: 0,
          plays_without_duration: 0,
        },
        lastfm: {
          loved_plays: 0,
          mbid_plays: 0,
          imported_plays: 0,
          backfill: { done: false, oldest_at: '', newest_at: '' },
        },
      },
    }
    loading.value = false

    const html = await render(StatsView)

    expect(html).toContain(t('stats.profileEmpty'))
    expect(html).not.toContain('undefined')
    expect(html).not.toContain('Invalid Date')
  })

  it('renders selected-period aggregates across Stats panels', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, days, load } = useStats()
    await load()
    days.value = 7
    stats.value.playback.period = {
      days: 7,
      range: 'days',
      total: 2,
      by_source: { downtify: 1, spotify: 0, lastfm: 1 },
      unique: { tracks: 2, artists: 2, albums: 2 },
      top_tracks: [
        {
          summary: 'Period Artist - Period Track',
          artist: 'Period Artist',
          title: 'Period Track',
          album: 'Period Album',
          count: 2,
        },
      ],
      top_artists: [{ artist: 'Period Artist', count: 2 }],
      top_albums: [
        { album: 'Period Album', artist: 'Period Artist', count: 2 },
      ],
      recent: [
        {
          at: '2026-11-26T21:15:00+00:00',
          date: '2026-11-26',
          summary: 'Period Artist - Period Track',
          artist: 'Period Artist',
          title: 'Period Track',
          album: 'Period Album',
          context: '',
          context_type: '',
          source: 'lastfm',
        },
      ],
      weeks: [{ start: '2026-11-21', end: '2026-11-27', count: 2 }],
    }

    const html = await render(StatsView)

    expect(html).toContain('Period Track')
    expect(html).toContain('Period Artist')
    expect(html).toContain('Period Album')
    expect(html.match(/stat-reveal[^>]*>\s*2\s*<\/div>/g)).toHaveLength(4)
    expect(html).not.toContain('Artist - Track')
    expect(html).not.toMatch(/>\s*Album\s*<\/h3>/)
    expect(html).toMatch(/data-play-count[^>]*>2</)
    expect(html).not.toMatch(/aria-checked="true"[^>]*aria-label="All time"/)
    expect(html).toMatch(/<section[^>]*aria-label="7 days"/)
    expect(html).toContain(weekLabel('2026-11-21', '2026-11-27'))

    // An older payload without the new period lists falls back to all-time.
    stats.value.playback.period = {
      days: 7,
      range: 'days',
      total: 2,
      by_source: { downtify: 1, spotify: 0, lastfm: 1 },
    }
    const fallbackHtml = await render(StatsView)

    expect(fallbackHtml).toMatch(/stat-reveal[^>]*>\s*4\s*<\/div>/)
    expect(fallbackHtml).toMatch(/stat-reveal[^>]*>\s*8\s*<\/div>/)
    expect(fallbackHtml).toContain('Artist')
    expect(fallbackHtml).toContain('Track')
    expect(fallbackHtml).toContain('Album')
    expect(fallbackHtml).toContain('data-source="lastfm"')
    expect(fallbackHtml).not.toContain('Period Track')

    // A payload without any period block uses the all-time total.
    delete stats.value.playback.period
    const legacyHtml = await render(StatsView)
    expect(legacyHtml).toMatch(/stat-reveal[^>]*>\s*11\s*<\/div>/)
    days.value = 0
  })

  it('defaults to All time with six compact, fully labelled range options', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { load } = useStats()
    await load()

    const html = await render(StatsView)

    expect(html.match(/role="radio"/g)).toHaveLength(6)
    expect(html.match(/aria-checked="true"/g)).toHaveLength(1)
    for (const label of [
      t('stats.period7'),
      t('stats.period30'),
      t('stats.period90'),
      t('stats.period180'),
      t('stats.period365'),
      t('stats.allTime'),
    ]) {
      expect(html, label).toContain(`aria-label="${label}"`)
    }
    for (const short of ['7', '30', '90', '180', '365', 'All']) {
      expect(html, short).toContain(`>${short}</span>`)
    }
  })

  it('shows a retryable range error when the payload is for another range', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, days, load } = useStats()
    await load()
    days.value = 7
    stats.value.playback.period = {
      days: 30,
      range: 'days',
      total: 99,
      by_source: { downtify: 1, spotify: 0, lastfm: 4 },
    }

    const html = await render(StatsView)

    expect(html).toContain(t('stats.rangeMismatch'))
    expect(html).toContain(t('stats.rangeMismatchHint'))
    expect(html).toContain(t('common.retry'))
    expect(html).not.toMatch(/>\s*99\s*<\/div>/)
  })

  it('renders all-time monthly trend buckets with month labels', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    stats.value.playback.period.trend = {
      granularity: 'month',
      buckets: [
        { start: '2026-09-01', end: '2026-09-30', count: 4 },
        { start: '2026-10-01', end: '2026-10-31', count: 7 },
      ],
    }

    const html = await render(StatsView)

    expect(html).toContain(t('stats.trendMonthly'))
    expect(html).toContain(t('stats.trendFullHistory'))
    expect(html).toContain('Sep 2026')
    expect(html).toContain('Oct 2026')
    expect(html).not.toContain(t('stats.trendWeekly'))
  })

  it('renders shared ranks instead of positional indexes', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    stats.value.playback.period.top_tracks = [
      { summary: 'A - T', artist: 'A', title: 'T', count: 5, rank: 1 },
      { summary: 'B - U', artist: 'B', title: 'U', count: 2, rank: 3 },
    ]
    stats.value.playback.period.top_artists = [
      { artist: 'A', count: 5, rank: 1 },
      { artist: 'B', count: 2, rank: 3 },
    ]

    const html = await render(StatsView)

    expect(html.match(/>\s*03\s*<\/td>/g)).toHaveLength(1)
    expect(html.match(/>\s*03\s*<\/span>/g)).toHaveLength(1)
  })

  it('distinguishes an empty period from an empty archive', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    Object.assign(stats.value.playback.period, {
      total: 0,
      top_tracks: [],
      top_artists: [],
      top_albums: [],
      recent: [],
      trend: { granularity: 'week', buckets: [] },
    })

    const html = await render(StatsView)

    expect(html).toContain(t('stats.emptyPeriod'))
    expect(html).not.toContain(t('stats.profileEmpty'))
  })
})

describe('StatsView top album covers', () => {
  beforeEach(() => {
    libraryMock.albums.value = []
    libraryMock.albumsComplete.value = true
    libraryMock.ensureAlbums.mockReset()
    libraryMock.ensureAlbums.mockImplementation(() => Promise.resolve())
  })

  async function renderWith({ library = [], topAlbums = [] } = {}) {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    libraryMock.albums.value = library
    stats.value.playback.profile.top_albums = topAlbums
    return render(StatsView)
  }

  it('renders the matching library cover with the album as alt text', async () => {
    const html = await renderWith({
      library: [
        {
          artist: 'Artist',
          title: 'Album',
          cover: '/cover?file=Artist%20-%20Album.jpg',
        },
      ],
      topAlbums: [{ album: 'Album', artist: 'Artist', count: 11 }],
    })

    expect(html).toContain('/cover?file=Artist%20-%20Album.jpg')
    expect(html).toMatch(/<img[^>]*alt="Album"/)
  })

  it('keeps the initials fallback when no library album matches', async () => {
    const html = await renderWith({
      library: [
        {
          artist: 'Other',
          title: 'Other Album',
          cover: '/cover?file=other.jpg',
        },
      ],
      topAlbums: [{ album: 'Unmatched Album', artist: 'Nobody', count: 3 }],
    })

    expect(html).not.toContain('/cover?file=')
    expect(html).toContain('>UA</span>')
  })

  it("picks each row's own cover when two artists share an album title", async () => {
    const html = await renderWith({
      library: [
        {
          artist: 'Artist One',
          title: 'Same Title',
          cover: '/cover?file=one.jpg',
        },
        {
          artist: 'Artist Two',
          title: 'Same Title',
          cover: '/cover?file=two.jpg',
        },
      ],
      topAlbums: [
        { album: 'Same Title', artist: 'Artist One', count: 4 },
        { album: 'Same Title', artist: 'Artist Two', count: 2 },
      ],
    })

    expect(html).toContain('/cover?file=one.jpg')
    expect(html).toContain('/cover?file=two.jpg')
    expect(html.indexOf('/cover?file=one.jpg')).toBeLessThan(
      html.indexOf('/cover?file=two.jpg')
    )
  })

  it('matches artist + album case-insensitively', async () => {
    const html = await renderWith({
      library: [
        { artist: 'artist', title: 'album', cover: '/cover?file=lower.jpg' },
      ],
      topAlbums: [{ album: 'ALBUM', artist: 'ARTIST', count: 5 }],
    })

    expect(html).toContain('/cover?file=lower.jpg')
  })

  it('truncates long localized album and artist names', async () => {
    const longAlbum =
      'An Extremely Long Album Title That Must Not Break The Grid'
    const longArtist = 'A Very Long Localized Artist Name With Many Words'
    const html = await renderWith({
      topAlbums: [{ album: longAlbum, artist: longArtist, count: 1 }],
    })

    expect(html).toContain(longAlbum)
    expect(html).toContain(longArtist)
    expect(html).toContain('mt-3 truncate font-bold')
    expect(html).toContain('mt-1 truncate text-[13px] text-muted')
  })

  it('guards the background album lookup against rejection', () => {
    const source = readView('StatsView.vue')

    expect(source).toMatch(/if \(!library\.albumsComplete\.value\)/)
    expect(source).toMatch(/library\.ensureAlbums\(\)\.catch\(/)
  })
})

describe('StatsView track artwork and navigation', () => {
  beforeEach(() => {
    libraryMock.albums.value = [
      {
        artist: 'Artist',
        title: 'Album',
        cover: '/cover?file=Artist%20-%20Album.jpg',
      },
    ]
    libraryMock.albumsComplete.value = true
    libraryMock.ensureAlbums.mockReset()
    libraryMock.ensureAlbums.mockImplementation(() => Promise.resolve())
  })

  async function renderStats(mutate) {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    if (mutate) mutate(stats.value.playback)
    return render(StatsView)
  }

  it('shows the album cover beside the top track, top rows and recent plays', async () => {
    const html = await renderStats()

    const count = html.split('/cover?file=Artist%20-%20Album.jpg').length - 1
    // Hero, top-track row, recent-play row, and the top-album tile.
    expect(count).toBeGreaterThanOrEqual(4)
    expect(html).toMatch(/<img[^>]*alt="Album"/)
  })

  it('links album tiles and track rows to the Album page', async () => {
    const html = await renderStats()

    const albumLinks = html.match(
      /<a data-route="Album" data-artist="Artist" data-title="Album"/g
    )
    expect(albumLinks?.length || 0).toBeGreaterThanOrEqual(3)
  })

  it('falls back to the Artist page for a track with no album', async () => {
    const html = await renderStats((playback) => {
      playback.period = {
        days: 0,
        range: 'all',
        total: 1,
        by_source: { downtify: 1, spotify: 0, lastfm: 0 },
        top_tracks: [{ artist: 'Solo', title: 'Single', album: '', count: 1 }],
        recent: [
          {
            at: '2026-11-26T21:15:00+00:00',
            date: '2026-11-26',
            artist: 'Solo',
            title: 'Single',
            album: '',
            source: 'downtify',
          },
        ],
      }
    })

    expect(html).toContain(
      '<a data-route="Artist" data-artist data-title="Solo"'
    )
  })

  it('uses the cover file the server resolved for a track row', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    libraryMock.albums.value = []
    stats.value.playback.top_tracks[0].cover_file =
      'Artist/Album/Artist - Track.mp3'

    const html = await render(StatsView)

    expect(html).toContain(
      '/cover?file=Artist%2FAlbum%2FArtist%20-%20Track.mp3'
    )
  })

  it('keeps the letter fallback when the library has no matching album', async () => {
    libraryMock.albums.value = []
    const html = await renderStats()

    expect(html).not.toContain('/cover?file=')
    expect(html).toContain('cover-parallax')
  })
})

describe('StatsView compact display scale', () => {
  it('restyles the Stats-only cover fallback to display initials', async () => {
    const StatsView = (await import('/src/views/StatsView.vue')).default
    const { stats, load } = useStats()
    await load()
    libraryMock.albums.value = []
    stats.value.playback.profile.top_albums = [
      { album: 'Unmatched Album', artist: 'Nobody', count: 3 },
    ]

    const html = await render(StatsView)

    expect(html).toContain('>UA</span>')
    // SSR escapes `&` to `&amp;` inside class attributes.
    for (const cls of [
      '_.eyebrow]:font-display',
      '_.eyebrow]:text-[24px]',
      '_.eyebrow]:font-bold',
      '_.eyebrow]:text-fg',
    ]) {
      expect(html, cls).toContain(cls)
    }
  })

  it('renders one selected-period total without the removed sidebar card', () => {
    const source = readView('StatsView.vue')

    expect(source).toContain('value: number(periodTotal.value)')
    expect(source).not.toMatch(/number\(period\.total \?\? 0\)/)
  })

  it('uses the approved compact classes and drops the oversized ones', () => {
    const source = readView('StatsView.vue')

    for (const cls of [
      'sm:text-[32px]',
      'text-[28px]',
      'text-[24px]',
      'text-[20px]',
    ]) {
      expect(source, cls).toContain(cls)
    }
    // The approved 30px period total uses the `text-3xl` utility, so the
    // oversized arbitrary values must be gone from every display role.
    for (const cls of [
      'sm:text-[42px]',
      'text-[34px]',
      'text-[36px]',
      'text-[30px]',
    ]) {
      expect(source, cls).not.toContain(cls)
    }
  })
})

describe('CollectionsView', () => {
  it('renders its title through PageHeader', async () => {
    const CollectionsView = (await import('/src/views/CollectionsView.vue'))
      .default
    const html = await render(CollectionsView)
    expectPageHeader(html, t('collections.title'))
  })
})
