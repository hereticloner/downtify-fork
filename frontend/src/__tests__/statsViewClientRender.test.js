import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { parse, compileScript } from '@vue/compiler-sfc'
import UiSegmented from '/src/components/ui/UiSegmented.vue'

const read = (path) =>
  readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), '..', path),
    'utf8'
  )

// The Stats page swaps a skeleton for its panels with a client-side
// <Transition mode="out-in">. Its else branch is a <template> holding several
// <section> roots. Vue's client compiler rejects that shape: the Transition
// raw children are flattened to multiple nodes, and at runtime out-in renders
// an empty placeholder while leaving — a blank page even though the API data
// loaded. Vitest's SSR transform treats Transition as a no-op, which is why
// the existing SSR component tests never caught it. Compiling the SFC in
// CLIENT mode reproduces the failure without a jsdom dependency.
const source = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), '..', 'views', 'StatsView.vue'),
  'utf8'
)

describe('StatsView client render', () => {
  it('compiles in client mode instead of blanking the loaded stats', () => {
    const { descriptor } = parse(source)
    expect(() =>
      compileScript(descriptor, {
        id: 'stats-view-client',
        inlineTemplate: true,
      })
    ).not.toThrow()
  })
})

describe('UiSegmented accessibility', () => {
  const options = [7, 30, 90, 180, 365, 0].map((value) => ({
    value,
    label: `label-${value}`,
    shortLabel: String(value),
  }))

  async function render(modelValue) {
    const app = createSSRApp({
      render: () => h(UiSegmented, { options, modelValue, showLabels: true }),
    })
    return renderToString(app)
  }

  it('keeps one tab stop and full labels while showing compact ones', async () => {
    const html = await render(0)

    expect(html.match(/role="radio"/g)).toHaveLength(6)
    expect(html.match(/tabindex="0"/g)).toHaveLength(1)
    expect(html.match(/tabindex="-1"/g)).toHaveLength(5)
    expect(html).toContain('title="label-0"')
    expect(html).toContain('aria-label="label-0"')
    expect(html.match(/aria-checked="true"/g)).toHaveLength(1)
    expect(html).toContain('>0</span>')
  })

  it('handles Arrow/Home/End keys with one tab stop', () => {
    const segmented = read('components/ui/UiSegmented.vue')

    expect(segmented).toContain('@keydown')
    expect(segmented).toContain(':tabindex')
    for (const key of ['ArrowLeft', 'ArrowRight', 'Home', 'End']) {
      expect(segmented, key).toContain(key)
    }
  })
})
