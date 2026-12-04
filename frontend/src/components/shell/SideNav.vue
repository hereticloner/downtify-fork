<template>
  <nav
    class="sticky top-11 z-20 h-10 shrink-0 items-stretch overflow-x-auto overflow-y-hidden border-b-2 border-line bg-bg [scrollbar-width:none] [&::-webkit-scrollbar]:hidden md:top-12"
    :aria-label="t('nav.main')"
  >
    <template v-for="item in items" :key="item.name">
      <!-- Library carries the extra destinations in a hover/focus menu. -->
      <div
        v-if="item.children"
        class="relative flex shrink-0 items-stretch"
        @mouseenter="showMenu"
        @mouseleave="hideMenu"
        @focusin="showMenu"
        @focusout="onFocusOut"
      >
        <RouterLink
          :to="{ name: item.name }"
          class="flex shrink-0 items-center gap-2 border-r-2 border-line px-3 transition-colors duration-100"
          :class="
            isActive(item)
              ? 'bg-invert text-on-invert'
              : 'text-muted hover:bg-surface-2 hover:text-accent'
          "
          :title="t(item.label)"
          :aria-current="isActive(item) ? 'page' : undefined"
          aria-haspopup="true"
          :aria-expanded="menuOpen"
        >
          <AppIcon :name="item.icon" :size="15" />
          <span
            class="eyebrow"
            :class="isActive(item) ? 'text-on-invert' : 'text-current'"
            >{{ t(item.label) }}</span
          >
          <AppIcon name="chevron-down" :size="12" class="opacity-60" />
        </RouterLink>
      </div>

      <RouterLink
        v-else
        :to="{ name: item.name }"
        class="flex shrink-0 items-center gap-2 border-r-2 border-line px-3 transition-colors duration-100"
        :class="
          isActive(item)
            ? 'bg-invert text-on-invert'
            : 'text-muted hover:bg-surface-2 hover:text-accent'
        "
        :title="t(item.label)"
        :aria-current="isActive(item) ? 'page' : undefined"
      >
        <AppIcon :name="item.icon" :size="15" />
        <span
          class="eyebrow"
          :class="isActive(item) ? 'text-on-invert' : 'text-current'"
          >{{ t(item.label) }}</span
        >
        <span
          v-if="item.name === 'Queue' && pending"
          class="mono flex h-[18px] min-w-[18px] items-center justify-center px-1"
          :class="countClass(isActive(item))"
          :title="queuePaused ? t('queue.pausedTitle') : undefined"
          >{{ pending }}</span
        >
      </RouterLink>
    </template>

    <div class="ml-auto hidden shrink-0 items-center gap-3 px-3 xl:flex">
      <a
        v-if="update?.update_available"
        :href="update.release_url"
        target="_blank"
        rel="noopener"
        class="eyebrow flex h-[24px] items-center gap-1.5 bg-invert px-2 text-on-invert"
        :title="t('nav.updateAvailable', { version: update.latest_version })"
      >
        <AppIcon name="sparkle" :size="12" />
        {{ t('nav.updateAvailable', { version: update.latest_version }) }}
      </a>
      <span v-if="version" class="mono text-faint">Downtify {{ version }}</span>
    </div>
  </nav>

  <Teleport to="body">
    <div
      v-if="menuOpen"
      ref="menuEl"
      class="fixed z-[60] min-w-48 border-2 border-line bg-bg"
      :style="menuStyle"
      @mouseenter="cancelHide"
      @mouseleave="hideMenu"
      @focusin="cancelHide"
      @focusout="onFocusOut"
    >
      <RouterLink
        v-for="child in libraryChildren"
        :key="child.name"
        :to="{ name: child.name }"
        class="flex h-10 items-center gap-2 border-b-2 border-line px-3 text-sm transition-colors duration-100 last:border-b-0"
        :class="
          isActive(child)
            ? 'bg-invert text-on-invert'
            : 'text-muted hover:bg-surface-2 hover:text-accent'
        "
        @click="menuOpen = false"
      >
        <AppIcon :name="child.icon" :size="15" />
        <span class="eyebrow">{{ t(child.label) }}</span>
      </RouterLink>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'
import { useI18n } from '/src/i18n'
import { useQueuePause } from '/src/model/queuePause'
import { useUpdateCheck } from '/src/model/updateCheck'
import { usePendingCount } from './navState'

const { t } = useI18n()
const route = useRoute()
const pending = usePendingCount()
const queuePaused = useQueuePause().paused
const update = useUpdateCheck().status
const version = computed(() => {
  const v = localStorage.getItem('version')
  return v && v !== '0.0.0' ? v : ''
})

const items = [
  { name: 'Home', icon: 'home', label: 'nav.home' },
  {
    name: 'Search',
    icon: 'search',
    label: 'nav.search',
    match: ['Link', 'TopSongs'],
  },
  {
    name: 'Library',
    icon: 'library',
    label: 'nav.library',
    match: [
      'Album',
      'Artist',
      'Playlist',
      'LibraryHealth',
      'LyricsHealth',
      'Collections',
      'Charts',
    ],
    children: [
      { name: 'Collections', icon: 'list', label: 'collections.title' },
      { name: 'Charts', icon: 'trending', label: 'nav.charts' },
    ],
  },
  { name: 'Stats', icon: 'gauge', label: 'stats.title' },
  { name: 'Queue', icon: 'download', label: 'nav.queue' },
  {
    name: 'Discover',
    icon: 'sparkle',
    label: 'nav.discover',
    match: ['FinderBrowse'],
  },
  { name: 'Monitor', icon: 'radar', label: 'nav.monitor' },
  { name: 'Settings', icon: 'settings', label: 'nav.settings' },
]

const libraryChildren = items.find((item) => item.children)?.children || []

const menuOpen = ref(false)
const menuStyle = ref({})
const menuEl = ref(null)
let closeTimer = null

function showMenu(event) {
  cancelHide()
  const rect = event.currentTarget.getBoundingClientRect()
  menuStyle.value = { left: `${rect.left}px`, top: `${rect.bottom}px` }
  menuOpen.value = true
}

function hideMenu() {
  cancelHide()
  closeTimer = setTimeout(() => {
    menuOpen.value = false
  }, 120)
}

function cancelHide() {
  if (closeTimer) {
    clearTimeout(closeTimer)
    closeTimer = null
  }
}

function onFocusOut(event) {
  const next = event.relatedTarget
  if (
    next &&
    (event.currentTarget.contains(next) || menuEl.value?.contains(next))
  )
    return
  hideMenu()
}

watch(
  () => route.fullPath,
  () => (menuOpen.value = false)
)

function isActive(item) {
  return route.name === item.name || (item.match || []).includes(route.name)
}

// The queue count reads as a block against the tab it sits in: ink on the
// plain strip, paper on the inverted active one.
function countClass(active) {
  if (queuePaused.value) return 'border border-line-3 text-muted'
  return active ? 'bg-bg text-fg' : 'bg-invert text-on-invert'
}
</script>
