import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const readme = readFileSync(
  new URL('../../../README.md', import.meta.url),
  'utf8'
)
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

const sixRanges = /7\s*\/\s*30\s*\/\s*90\s*\/\s*180\s*\/\s*365/

describe('Stats documentation contract', () => {
  it('advertises the listening profile instead of removed dashboard panels', () => {
    const row = featureIndex
      .split('\n')
      .find((line) => line.startsWith('| [Stats](stats.md)'))

    expect(row).toContain('listening profile')
    expect(row).toMatch(sixRanges)
    expect(row).toMatch(/All[- ]time/i)
    expect(row).not.toMatch(/7\s*\/\s*30\s*\/\s*90\s*[- ]day/i)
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

  it('names all six ranges and the days=0 All-time sentinel in both docs', () => {
    for (const [label, doc] of [
      ['README', readme],
      ['Stats feature', statsFeature],
    ]) {
      expect(doc, `${label} must name all six ranges`).toMatch(sixRanges)
      expect(doc, `${label} must name the days=0 sentinel`).toContain('days=0')
      expect(doc, `${label} must name All time`).toMatch(/All[- ]time/i)
      expect(doc, `${label} must say there is no day picker`).toMatch(
        /no day picker/i
      )
    }
  })

  it('says the six-range control applies to every Stats panel', () => {
    const periodScope = statsFeature.slice(
      statsFeature.indexOf('## Period and account scope'),
      statsFeature.indexOf('## Profile masthead')
    )

    expect(periodScope).toMatch(sixRanges)
    expect(periodScope).toContain('days=0')
    for (const phrase of [
      'totals',
      'source split',
      'unique counts',
      'top lists',
      'recent plays',
      'weekly buckets',
      'trend',
    ]) {
      expect(periodScope.toLowerCase()).toContain(phrase)
    }
  })

  it('separates global metadata from range-scoped fields', () => {
    expect(statsFeature).toMatch(/global metadata/i)
    expect(statsFeature).toMatch(/does not change with the selected range/i)
    for (const phrase of [
      'Archive first/last dates',
      'imported Last.fm row count',
      'backfill state',
    ]) {
      expect(statsFeature.toLowerCase()).toContain(phrase.toLowerCase())
    }
  })

  it('documents period.range and period.trend with weekly finite/monthly all-time semantics', () => {
    for (const [label, doc] of [
      ['Stats feature', statsFeature],
      ['API reference', apiReference],
    ]) {
      expect(doc, `${label} must name period.range`).toContain('period.range')
      expect(doc, `${label} must name period.trend`).toContain('period.trend')
      expect(doc, `${label} must name the trend granularity`).toContain(
        'granularity'
      )
      expect(doc, `${label} must describe finite weekly buckets`).toContain(
        'seven-day'
      )
      expect(doc, `${label} must describe all-time monthly buckets`).toContain(
        'calendar-month'
      )
    }
  })

  it('documents period panels as additive with all-time compatibility fields', () => {
    const start = apiReference.indexOf('### `GET /api/stats`')
    const end = apiReference.indexOf('\n---', start)
    const section = apiReference.slice(start, end)

    for (const field of [
      'period.range',
      'period.trend',
      'period.unique',
      'period.top_tracks',
      'period.top_artists',
      'period.top_albums',
      'period.recent',
      'period.weeks',
      'rank',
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
    expect(section).toMatch(/days=0/)
  })

  it('keeps the profile and period unique examples consistent', () => {
    expect(apiReference).toContain(
      '"unique": { "tracks": 2, "artists": 2, "albums": 1 }'
    )
    expect(apiReference).not.toContain(
      '"unique": { "tracks": 3, "artists": 3, "albums": 1 }'
    )
  })

  it('says new Stats copy is English-only with fallback, not eight translations', () => {
    expect(statsFeature).toContain('English-only')
    expect(statsFeature).toMatch(/fall back to English/i)
    expect(statsFeature).toMatch(/seven (other )?locales/i)
    expect(statsFeature).not.toMatch(/eight duplicated translations/i)
  })

  it('labels Phase 2-3 as planned follow-up, not shipped behavior', () => {
    expect(statsFeature).toContain('Phase 2')
    expect(statsFeature).toContain('Phase 3')
    expect(statsFeature).toMatch(/planned follow-up/i)
    expect(statsFeature).toMatch(/not shipped/i)
  })
})
