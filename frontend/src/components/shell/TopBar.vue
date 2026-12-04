<template>
  <header class="sticky top-0 z-30 border-b-2 border-line bg-bg">
    <div class="flex h-11 items-stretch xl:h-16">
      <!-- Below xl the menu lives behind this block. -->
      <button
        type="button"
        class="flex w-11 shrink-0 items-center justify-center border-r-2 border-line text-fg transition-colors duration-100 hover:bg-surface-2 xl:hidden"
        :aria-label="t('nav.more')"
        aria-haspopup="dialog"
        @click="$emit('menu')"
      >
        <AppIcon name="menu" :size="20" />
      </button>

      <RouterLink
        :to="{ name: 'Home' }"
        class="flex shrink-0 items-center gap-2 px-2.5 xl:px-4"
        :title="t('nav.home')"
      >
        <AppLogo :size="22" />
        <span
          class="text-display text-[15px] font-bold tracking-[0.06em] uppercase xl:text-[20px] xl:tracking-[0.08em]"
          >Downtify</span
        >
      </RouterLink>

      <!-- Desktop: the destinations sit in the bar itself, the active one
           marked by the accent underline on the bar's rule. -->
      <nav
        class="hidden min-w-0 items-stretch xl:flex"
        :aria-label="t('nav.main')"
      >
        <template v-for="item in items" :key="item.name">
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
              class="flex shrink-0 items-center gap-1 border-b-[3px] px-2.5 transition-colors duration-100"
              :class="itemClass(item)"
              :title="t(item.label)"
              :aria-current="isActive(item) ? 'page' : undefined"
              aria-haspopup="true"
              :aria-expanded="menuOpen"
            >
              <span class="eyebrow text-[12px] text-current">{{
                t(item.label)
              }}</span>
              <AppIcon name="chevron-down" :size="11" class="opacity-50" />
            </RouterLink>
          </div>

          <RouterLink
            v-else
            :to="{ name: item.name }"
            class="flex shrink-0 items-center gap-1.5 border-b-[3px] px-2.5 transition-colors duration-100"
            :class="itemClass(item)"
            :title="t(item.label)"
            :aria-current="isActive(item) ? 'page' : undefined"
          >
            <span class="eyebrow text-[12px] text-current">{{
              t(item.label)
            }}</span>
            <span
              v-if="item.name === 'Queue' && pending"
              class="mono flex h-[17px] min-w-[17px] items-center justify-center px-1"
              :class="countClass"
              :title="queuePaused ? t('queue.pausedTitle') : undefined"
              >{{ pending }}</span
            >
          </RouterLink>
        </template>
      </nav>

      <!-- One search box, shared by both layouts: inline on desktop and
           dropped below the bar on a phone. -->
      <div
        class="min-w-0 xl:flex xl:flex-1 xl:items-center xl:justify-end xl:px-3"
        :class="
          searchOpen
            ? 'max-xl:absolute max-xl:inset-x-0 max-xl:top-full max-xl:z-10 max-xl:border-t-2 max-xl:border-b-2 max-xl:border-line max-xl:bg-bg max-xl:p-1'
            : 'max-xl:hidden'
        "
      >
        <GlobalSearch class="w-full xl:max-w-[240px]" />
      </div>

      <div class="ml-auto flex shrink-0 items-stretch xl:ml-0">
        <div class="hidden items-center gap-1 px-1 xl:flex">
          <UiIconButton
            icon="chevron-left"
            :label="t('nav.back')"
            size="sm"
            :disabled="!canGoBack"
            @click="router.back()"
          />
          <UiIconButton
            icon="chevron-right"
            :label="t('nav.forward')"
            size="sm"
            :disabled="!canGoForward"
            @click="router.forward()"
          />
        </div>
        <div class="hidden items-center gap-1 px-1 xl:flex">
          <UiIconButton
            icon="keyboard"
            :label="t('shortcuts.title')"
            size="sm"
            @click="openShortcuts"
          />
          <a
            v-if="update?.update_available"
            :href="update.release_url"
            target="_blank"
            rel="noopener"
            class="flex size-7 items-center justify-center text-accent transition-colors duration-100 hover:bg-surface-2"
            :title="
              t('nav.updateAvailable', { version: update.latest_version })
            "
          >
            <AppIcon name="sparkle" :size="15" />
          </a>
        </div>
        <div class="hidden items-center gap-1 px-1 sm:flex">
          <UiIconButton
            :icon="theme.resolved.value === 'dark' ? 'sun' : 'moon'"
            :label="
              theme.resolved.value === 'dark'
                ? t('settings.themeLight')
                : t('settings.themeDark')
            "
            size="sm"
            @click="theme.toggle()"
          />
        </div>

        <RouterLink
          :to="{ name: 'Queue' }"
          class="flex w-11 shrink-0 items-center justify-center gap-1 border-l-2 border-line text-fg transition-colors duration-100 hover:bg-surface-2 xl:hidden"
          :title="queuePaused ? t('queue.pausedTitle') : t('nav.queue')"
          :aria-label="t('nav.queue')"
          :aria-current="route.name === 'Queue' ? 'page' : undefined"
        >
          <AppIcon name="download" :size="18" />
          <span
            v-if="pending"
            class="mono text-[10px] font-bold"
            :class="queuePaused ? 'text-muted' : 'text-accent'"
            >{{ pending }}</span
          >
        </RouterLink>

        <button
          type="button"
          class="flex w-11 shrink-0 items-center justify-center border-l-2 border-line text-fg transition-colors duration-100 hover:bg-surface-2 xl:hidden"
          :class="searchOpen ? 'bg-invert text-on-invert' : ''"
          :aria-label="t('nav.search')"
          :aria-expanded="searchOpen"
          @click="toggleSearch"
        >
          <AppIcon name="search" :size="19" />
        </button>

        <div
          v-if="auth.user.value"
          class="hidden shrink-0 items-stretch border-l-2 border-line xl:flex"
        >
          <span
            class="mono hidden max-w-[14ch] items-center truncate px-2.5 text-muted 2xl:flex"
            >{{ auth.user.value.username }}</span
          >
          <UiIconButton
            v-if="!auth.authDisabled.value"
            icon="log-out"
            :label="t('nav.signOutAs', { name: auth.user.value.username })"
            size="sm"
            class="m-1.5"
            @click="auth.signOut"
          />
        </div>
      </div>
    </div>
  </header>

  <Teleport to="body">
    <div
      v-if="menuOpen"
      ref="menuEl"
      class="fixed z-[60] min-w-44 border-2 border-line bg-bg"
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
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'
import AppLogo from '../ui/AppLogo.vue'
import UiIconButton from '../ui/UiIconButton.vue'
import GlobalSearch from './GlobalSearch.vue'
import { useAuth } from '/src/model/auth'
import { useQueuePause } from '/src/model/queuePause'
import { useTheme } from '/src/model/theme'
import { useUi } from '/src/model/ui'
import { useUpdateCheck } from '/src/model/updateCheck'
import { useI18n } from '/src/i18n'
import { usePendingCount } from './navState'

defineEmits(['menu'])

const { t } = useI18n()
const router = useRouter()
const route = useRoute()
const theme = useTheme()
const auth = useAuth()
const ui = useUi()
const pending = usePendingCount()
const queuePaused = useQueuePause().paused
const update = useUpdateCheck().status
const searchOpen = ref(false)

const items = [
  { name: 'Home', label: 'nav.home' },
  {
    name: 'Search',
    label: 'nav.search',
    match: ['Link', 'TopSongs'],
  },
  {
    name: 'Library',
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
  { name: 'Stats', label: 'stats.title' },
  { name: 'Queue', label: 'nav.queue' },
  {
    name: 'Discover',
    label: 'nav.discover',
    match: ['FinderBrowse'],
  },
  { name: 'Monitor', label: 'nav.monitor' },
  { name: 'Settings', label: 'nav.settings' },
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

function isActive(item) {
  return route.name === item.name || (item.match || []).includes(route.name)
}

// The active destination is marked by the accent underline on the bar's
// rule, not a box.
function itemClass(item) {
  return isActive(item)
    ? 'border-accent text-fg'
    : 'border-transparent text-muted hover:text-fg'
}

const canGoBack = computed(() => {
  route.fullPath
  return !!window.history.state?.back
})
const canGoForward = computed(() => {
  route.fullPath
  return !!window.history.state?.forward
})

const countClass = computed(() => {
  if (queuePaused.value) return 'border border-line-3 text-muted'
  return 'bg-invert text-on-invert'
})

async function toggleSearch() {
  searchOpen.value = !searchOpen.value
  if (!searchOpen.value) return
  await nextTick()
  ui.focusSearch()
}

watch(
  () => route.fullPath,
  () => {
    searchOpen.value = false
    menuOpen.value = false
  }
)

function openShortcuts() {
  window.dispatchEvent(new KeyboardEvent('keydown', { key: '?' }))
}
</script>
