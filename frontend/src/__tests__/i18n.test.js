/**
 * Runtime behaviour of the i18n layer: key parity lives in the
 * dedicated gate `i18nParity.test.js`, this file covers `t()`,
 * placeholder interpolation and plural selection.
 */
import { afterEach, describe, expect, it } from 'vitest'
import { AVAILABLE_LOCALES, setLocale, t } from '../i18n'
import en from '../i18n/locales/en.js'

// Locales are lazy in production; the test reads them from disk so the
// parity assertions stay exhaustive without pulling them into the bundle.
const localeModules = import.meta.glob('../i18n/locales/*.js', {
  eager: true,
  import: 'default',
})
const messagesFor = (code) => localeModules[`../i18n/locales/${code}.js`]

/**
 * Recursively collect every dotted key path in an i18n object.
 * e.g. { settings: { title: '…' } }  →  ['settings.title']
 * Plural messages ({ one, other }) contribute one path per form.
 */
function allKeys(obj, prefix = '') {
  return Object.entries(obj).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key
    return typeof value === 'object' && value !== null
      ? allKeys(value, path)
      : [path]
  })
}

function valueAt(obj, key) {
  return key.split('.').reduce((cur, k) => cur?.[k], obj)
}

const enKeys = allKeys(en).sort()
// New Stats range copy ships in English only; the other locales rely on
// t()'s English fallback instead of duplicating these keys.
const ENGLISH_ONLY = new Set([
  'stats.emptyPeriod',
  'stats.period180',
  'stats.period365',
  'stats.rangeMismatch',
  'stats.rangeMismatchHint',
  'stats.trendFullHistory',
  'stats.trendMonthly',
  'stats.trendWeekly',
])
const parityKeys = enKeys.filter((key) => !ENGLISH_ONLY.has(key))
const placeholders = (text) =>
  [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort()

describe('i18n locale key consistency', () => {
  for (const { code } of AVAILABLE_LOCALES) {
    const messages = messagesFor(code)
    describe(code, () => {
      it('has exactly the same keys as en', () => {
        expect(allKeys(messages).sort()).toEqual(
          code === 'en' ? enKeys : parityKeys
        )
      })

      it('declares a language name', () => {
        expect(messages.language.name.length).toBeGreaterThan(0)
      })

      it('has no empty strings', () => {
        for (const key of allKeys(messages)) {
          expect(valueAt(messages, key), `${code}: "${key}" is empty`).not.toBe(
            ''
          )
        }
      })

      it('uses the same placeholders as en', () => {
        for (const key of enKeys) {
          // English-only keys are absent from the other locales by design.
          if (ENGLISH_ONLY.has(key)) continue
          // `one` forms may drop {count} ("Every hour").
          if (key.endsWith('.one')) continue
          const theirs = placeholders(valueAt(messages, key))
          const ours = placeholders(valueAt(en, key))
          expect(theirs, `${code}: "${key}"`).toEqual(ours)
        }
      })
    })
  }
})

describe('t()', () => {
  afterEach(async () => {
    await setLocale('en')
  })

  it('interpolates params', () => {
    expect(t('search.resultsFor', { query: 'abc' })).toBe('Results for “abc”')
  })

  it('picks plural forms from count', () => {
    expect(t('common.tracks', { count: 1 })).toBe('1 track')
    expect(t('common.tracks', { count: 3 })).toBe('3 tracks')
    expect(t('monitor.everyHours', { count: 1 })).toBe('Every hour')
  })

  it('formats numbers for the locale', () => {
    expect(t('common.tracks', { count: 1200 })).toBe('1,200 tracks')
  })

  it('uses the locale plural rules', async () => {
    await setLocale('pt-BR')
    expect(t('common.tracks', { count: 2 })).toBe('2 faixas')
    expect(t('common.tracks', { count: 1 })).toBe('1 faixa')
  })

  it('returns the key when a message is missing', () => {
    expect(t('nope.missing')).toBe('nope.missing')
  })
})
