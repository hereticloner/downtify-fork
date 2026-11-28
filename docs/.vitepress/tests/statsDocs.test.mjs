import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const statsFeature = readFileSync(
  new URL('../../features/stats.md', import.meta.url),
  'utf8'
)
const featureIndex = readFileSync(
  new URL('../../features/index.md', import.meta.url),
  'utf8'
)
const apiReference = readFileSync(
  new URL('../../api-reference.md', import.meta.url),
  'utf8'
)

describe('Stats documentation contract', () => {
  it('advertises the listening profile instead of removed dashboard panels', () => {
    const row = featureIndex
      .split('\n')
      .find((line) => line.startsWith('| [Stats](stats.md)'))

    expect(row).toContain('listening profile')
    expect(row).toContain('7/30/90-day window')
    expect(row).not.toMatch(
      /downloads-per-day|heatmap|playlists you played from/
    )
  })

  it('documents playback context as retained API data, not a rendered panel', () => {
    const start = apiReference.indexOf('### `POST /api/activity/playback`')
    const end = apiReference.indexOf('\n---', start)
    const section = apiReference.slice(start, end)

    expect(section).toContain('stores them with the canonical play')
    expect(section).toContain(
      'and returns them through the [Stats API](#stats)'
    )
    expect(section).not.toContain('page shows as "played from"')
  })

  it('says the 7/30/90-day control applies to every Stats panel', () => {
    const periodScope = statsFeature.slice(
      statsFeature.indexOf('## Period and account scope'),
      statsFeature.indexOf('## Profile masthead')
    )

    expect(periodScope).toMatch(/7\s*\/\s*30\s*\/\s*90/)
    for (const phrase of [
      'totals',
      'source split',
      'unique counts',
      'top lists',
      'recent plays',
      'weekly buckets',
    ]) {
      expect(periodScope.toLowerCase()).toContain(phrase)
    }
  })

  it('documents period panels as additive with all-time compatibility fields', () => {
    const start = apiReference.indexOf('### `GET /api/stats`')
    const end = apiReference.indexOf('\n---', start)
    const section = apiReference.slice(start, end)

    for (const field of [
      'period.unique',
      'period.top_tracks',
      'period.top_artists',
      'period.top_albums',
      'period.recent',
      'period.weeks',
    ]) {
      expect(section).toContain(field)
    }

    expect(section).toContain('`playback.total` is the all-time')
    expect(section).toContain('`playback.profile` is the all-time')
    expect(section).toContain('top_tracks` is also all-time')
    expect(section).toContain(
      'seven-day UTC buckets anchored at the window start'
    )
    expect(section).toContain('partial final bucket')
  })

  it('keeps the profile and period unique examples consistent', () => {
    expect(apiReference).toContain(
      '"unique": { "tracks": 2, "artists": 2, "albums": 1 }'
    )
    expect(apiReference).not.toContain(
      '"unique": { "tracks": 3, "artists": 3, "albums": 1 }'
    )
  })
})
