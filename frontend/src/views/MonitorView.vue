<template>
  <div class="flex flex-col">
    <PageHeader
      :title="t('monitor.title')"
      :subtitle="t('monitor.subtitle')"
      class="border-b-2 border-line"
    >
      <UiButton
        v-if="enabledInTab.length"
        variant="secondary"
        icon="retry"
        :loading="checkingAll"
        @click="checkAll"
      >
        {{ t('monitor.checkAll') }}
      </UiButton>
    </PageHeader>

    <UiTabs :items="tabs" :model-value="tab" />

    <!-- Add a watch: link block, interval block, primary block. -->
    <form
      class="flex flex-col gap-2 border-b-2 border-line bg-surface-2 px-4 py-3 sm:flex-row sm:items-center"
      @submit.prevent="add"
    >
      <label
        class="flex h-10 min-w-0 flex-1 items-center gap-2 border-2 border-line px-3 transition-colors duration-100 focus-within:border-accent"
      >
        <AppIcon name="link" :size="16" class="text-faint" />
        <span class="sr-only">{{ copy.urlLabel }}</span>
        <input
          v-model="newUrl[tab]"
          type="url"
          :placeholder="copy.urlPlaceholder"
          class="h-full min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-faint"
        />
      </label>
      <div class="flex items-center gap-2">
        <UiSelect
          v-model="newInterval"
          :options="intervalOptions(t)"
          :label="t('monitor.interval')"
          icon="clock"
          class="flex-1 sm:flex-none"
        />
        <UiButton
          type="submit"
          variant="primary"
          :icon="tab === 'artist' ? 'user' : 'radar'"
          :loading="adding"
          :disabled="!newUrl[tab].trim()"
        >
          {{ copy.add }}
        </UiButton>
      </div>
    </form>

    <div v-if="tab === 'artist'" class="border-b-2 border-line px-4 py-3">
      <ReleaseFilters
        v-model:types="newReleaseTypes"
        v-model:new-only="newOnly"
      />
    </div>

    <div
      v-if="addError[tab]"
      role="alert"
      class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b-2 border-line bg-surface-2 px-4 py-2 text-[13px] text-danger"
    >
      {{ addError[tab] }}
      <UiButton
        v-if="wrongKind"
        size="sm"
        variant="ghost"
        :icon-right="'chevron-right'"
        @click="moveToOtherTab"
      >
        {{
          wrongKind === 'artist'
            ? t('monitor.addUnderArtists')
            : t('monitor.addUnderPlaylists')
        }}
      </UiButton>
    </div>

    <p
      v-if="!explainerDismissed"
      class="flex items-start gap-2 border-b-2 border-line px-4 py-2.5 text-[13px] text-pretty text-muted"
    >
      <AppIcon name="info" :size="15" class="mt-0.5 shrink-0" />
      <span class="min-w-0 flex-1">{{ copy.explainer }}</span>
      <UiIconButton
        icon="x"
        :label="t('common.close')"
        size="sm"
        @click="dismissExplainer"
      />
    </p>

    <div
      v-if="loading && !items.length"
      class="flex flex-col border-b-2 border-line"
    >
      <UiSkeleton
        v-for="n in 4"
        :key="n"
        class="h-16 border-b border-line-2 last:border-b-0"
      />
    </div>

    <div v-else-if="!inTab.length" class="border-b-2 border-line p-4">
      <UiEmpty
        :icon="tab === 'artist' ? 'user' : 'playlist'"
        :title="copy.emptyTitle"
        :body="copy.emptyBody"
      />
    </div>

    <template v-else>
      <!-- Archive filters: one ruled strip, every control a block. -->
      <div
        class="flex flex-wrap items-center gap-2 border-b-2 border-line px-4 py-2"
      >
        <label
          class="flex h-9 min-w-0 flex-1 basis-48 items-center gap-2 border-2 border-line-2 px-2.5 transition-colors duration-100 focus-within:border-accent sm:max-w-xs"
        >
          <AppIcon name="filter" :size="15" class="text-faint" />
          <span class="sr-only">{{ t('monitor.searchPlaceholder') }}</span>
          <input
            ref="searchInput"
            v-model="query"
            type="search"
            :placeholder="t('monitor.searchPlaceholder')"
            class="h-full min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-faint"
          />
        </label>
        <span class="mono hidden text-faint xl:inline">{{
          t('monitor.shortcutHint')
        }}</span>
        <UiChips v-model="show" :items="showFilters" />
        <div class="ml-auto flex items-center gap-2">
          <UiSelect
            v-model="sortKey"
            :options="sortOptions"
            :label="t('library.sortBy')"
            icon="sort"
            size="sm"
          />
          <UiIconButton
            :icon="sortDir === 'asc' ? 'chevron-up' : 'chevron-down'"
            :label="
              sortDir === 'asc'
                ? t('monitor.ascending')
                : t('monitor.descending')
            "
            size="sm"
            @click="sortDir = sortDir === 'asc' ? 'desc' : 'asc'"
          />
        </div>
      </div>

      <div v-if="!visible.length" class="border-b-2 border-line p-4">
        <UiEmpty
          icon="filter"
          :title="t('library.noMatches')"
          :body="t('library.noMatchesHint')"
        >
          <UiButton variant="secondary" @click="clearFilters">
            {{ t('library.clearFilters') }}
          </UiButton>
        </UiEmpty>
      </div>

      <!-- Bulk bar: shares the table's ruled surface, never floats. -->
      <div
        v-if="selected.size"
        class="flex flex-wrap items-center gap-2 border-b-2 border-line bg-invert px-3 py-2 text-on-invert"
      >
        <span class="eyebrow text-on-invert">{{
          t('monitor.selected', { count: selected.size })
        }}</span>
        <UiButton size="sm" variant="photo" icon="retry" @click="bulkCheck">
          {{ t('monitor.bulkCheck') }}
        </UiButton>
        <UiButton
          size="sm"
          variant="photo"
          :icon="allSelectedEnabled ? 'pause' : 'play'"
          @click="bulkToggleEnabled"
        >
          {{
            allSelectedEnabled
              ? t('monitor.bulkPause')
              : t('monitor.bulkResume')
          }}
        </UiButton>
        <UiSelect
          :model-value="bulkInterval"
          :options="intervalOptions(t, bulkInterval)"
          :label="t('monitor.bulkInterval')"
          size="sm"
          @update:model-value="bulkSetInterval"
        />
        <UiButton size="sm" variant="photo" icon="trash" @click="bulkStop">
          {{ t('monitor.bulkStop') }}
        </UiButton>
        <UiButton
          size="sm"
          variant="photo"
          class="ml-auto"
          @click="clearSelected"
        >
          {{ t('monitor.clearSelection') }}
        </UiButton>
      </div>

      <!-- Watch table: 64px rows, a 16px status square, square actions. -->
      <div class="border-b-2 border-line">
        <div
          class="hidden h-9 items-center gap-3 border-b-2 border-line bg-surface-2 px-3 lg:grid lg:grid-cols-[32px_minmax(0,2fr)_112px_144px_168px_88px_56px_124px]"
        >
          <button
            type="button"
            role="checkbox"
            :aria-checked="allVisibleSelected"
            :aria-label="t('monitor.selectAll')"
            class="flex size-6 items-center justify-center border-2"
            :class="
              allVisibleSelected
                ? 'border-line bg-invert text-accent'
                : 'border-line-3 hover:border-line'
            "
            @click="toggleAllVisible"
          >
            <AppIcon
              v-if="allVisibleSelected"
              name="check"
              :size="10"
              stroke-width="3"
            />
          </button>
          <span class="eyebrow">{{
            tab === 'artist' ? t('monitor.colArtist') : t('monitor.colPlaylist')
          }}</span>
          <span class="eyebrow">{{ t('monitor.colSource') }}</span>
          <span class="eyebrow">{{ t('monitor.colChecks') }}</span>
          <span class="eyebrow">{{ t('monitor.colLastChecked') }}</span>
          <span class="eyebrow">{{ t('monitor.colSize') }}</span>
          <span class="eyebrow">{{ t('monitor.colActive') }}</span>
          <span aria-hidden="true" />
        </div>

        <ul class="flex flex-col">
          <li
            v-for="item in visible"
            :key="item.id"
            class="grid grid-cols-[32px_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 border-b border-line-2 px-3 py-2 transition-colors duration-100 last:border-b-0 hover:bg-surface-2 lg:min-h-16 lg:grid-cols-[32px_minmax(0,2fr)_112px_144px_168px_88px_56px_124px] lg:gap-3 lg:py-0"
            :class="selected.has(item.id) ? 'bg-surface-2' : ''"
            @click.shift="onRowShiftClick($event, item)"
          >
            <button
              type="button"
              role="checkbox"
              :aria-checked="selected.has(item.id)"
              :aria-label="item.name"
              class="flex size-6 items-center justify-center border-2"
              :class="
                selected.has(item.id)
                  ? 'border-line bg-invert text-accent'
                  : 'border-line-3 hover:border-line'
              "
              @click="toggleSelected(item, $event)"
            >
              <AppIcon
                v-if="selected.has(item.id)"
                name="check"
                :size="10"
                stroke-width="3"
              />
            </button>

            <div
              class="flex min-w-0 items-center gap-3"
              :class="item.enabled ? '' : 'opacity-50'"
            >
              <CoverArt
                :src="tab === 'artist' ? artistCover(item) : ''"
                :name="item.name"
                :icon="tab === 'artist' ? 'user' : 'playlist'"
                :letter-size="14"
                :icon-size="16"
                class="size-10"
              />
              <div class="min-w-0">
                <button
                  type="button"
                  class="block max-w-full truncate text-left text-[13px] font-semibold hover:underline"
                  @click="editing = item"
                >
                  {{ item.name }}
                </button>
                <a
                  :href="item.url"
                  target="_blank"
                  rel="noopener"
                  :title="item.url"
                  class="mono block truncate text-muted hover:text-fg hover:underline"
                  >{{ displayUrl(item.url) }}</a
                >
                <div
                  v-if="progressFor(item)"
                  class="mt-1.5 flex items-center gap-2"
                >
                  <UiProgress
                    class="w-32"
                    :value="progressPercent(item)"
                    :indeterminate="!progressFor(item).total"
                  />
                  <span class="mono tabular text-muted">
                    {{ progressLabel(item) }}
                  </span>
                </div>
                <span
                  v-if="
                    releaseFilterSummary(item).types.length ||
                    releaseFilterSummary(item).newOnly
                  "
                  class="mt-1 flex flex-wrap gap-1"
                >
                  <UiBadge v-if="releaseFilterSummary(item).types.length">
                    {{
                      releaseFilterSummary(item)
                        .types.map((type) => t(`monitor.release.${type}`))
                        .join(' · ')
                    }}
                  </UiBadge>
                  <UiBadge
                    v-if="releaseFilterSummary(item).newOnly"
                    tone="accent"
                  >
                    {{ t('monitor.newOnlyBadge') }}
                  </UiBadge>
                </span>
              </div>
            </div>

            <div class="flex items-center justify-end gap-1 lg:order-last">
              <UiMenu
                :items="menuFor(item)"
                :label="t('common.more')"
                size="touch"
              />
            </div>

            <div
              class="col-span-3 flex flex-wrap items-center gap-2 lg:contents"
            >
              <span class="lg:block">
                <WatchSourceBadge :source="item.source" />
              </span>
              <UiSelect
                :model-value="item.interval_minutes"
                :options="intervalOptions(t, item.interval_minutes)"
                :label="t('monitor.interval')"
                size="sm"
                @update:model-value="
                  (value) => update(item, { interval_minutes: value })
                "
              />
              <span
                class="mono flex min-w-0 items-center gap-1.5 truncate text-muted"
              >
                <AppIcon name="clock" :size="13" class="lg:hidden" />
                {{
                  item.last_checked
                    ? timeAgo(item.last_checked, locale)
                    : t('monitor.never')
                }}
                <span v-if="nextDueLabel(t, item)" class="text-faint"
                  >· {{ nextDueLabel(t, item) }}</span
                >
              </span>
              <span class="mono tabular text-muted">
                {{
                  tab === 'artist'
                    ? t('monitor.releases', { count: item.last_track_count })
                    : t('common.tracks', { count: item.last_track_count })
                }}
              </span>
              <span class="ml-auto flex items-center justify-end lg:ml-0">
                <!-- Status: one 16px square, filled while the watch is on. -->
                <button
                  type="button"
                  role="switch"
                  :aria-checked="item.enabled"
                  :aria-label="`${t('monitor.colActive')}: ${item.name}`"
                  class="flex size-11 items-center justify-center lg:size-6"
                  @click="update(item, { enabled: !item.enabled })"
                >
                  <span
                    class="flex size-4 items-center justify-center border-2 transition-colors duration-100"
                    :class="
                      item.enabled
                        ? 'border-line bg-invert text-accent'
                        : 'border-line-3 bg-transparent hover:border-line'
                    "
                  >
                    <AppIcon
                      v-if="item.enabled"
                      name="check"
                      :size="10"
                      stroke-width="3"
                    />
                  </span>
                </button>
              </span>
            </div>
          </li>
        </ul>
      </div>
    </template>

    <WatchEditDialog
      :watch="editing"
      :cover="editing && tab === 'artist' ? artistCover(editing) : ''"
      @close="editing = null"
      @saved="onSaved"
    />

    <UiModal
      :open="!!previewWatch"
      :title="t('monitor.previewTitle', { name: previewWatch?.name || '' })"
      :description="t('monitor.previewHint')"
      width="sm:max-w-2xl"
      @close="closePreview"
    >
      <div v-if="previewLoading" class="flex flex-col gap-2">
        <UiSkeleton class="h-4 w-full" />
        <UiSkeleton class="h-4 w-5/6" />
        <UiSkeleton class="h-4 w-2/3" />
      </div>
      <p v-else-if="previewError" class="text-sm text-danger">
        {{ previewError }}
      </p>
      <template v-else>
        <p v-if="previewEmpty" class="text-sm text-muted">
          {{ t('monitor.previewEmpty') }}
        </p>
        <ul v-else-if="previewTracks.length" class="flex flex-col">
          <li
            v-for="track in previewTracks"
            :key="track.song_id"
            class="flex items-baseline gap-3 border-b border-line-2 py-2 last:border-b-0"
          >
            <span class="mono text-faint">{{
              previewTracks.indexOf(track) + 1
            }}</span>
            <span class="min-w-0 flex-1">
              <span class="block truncate text-sm">{{ track.name }}</span>
              <span class="block truncate text-[12px] text-muted">{{
                (track.artists || []).join(', ')
              }}</span>
            </span>
          </li>
        </ul>
        <ul v-else class="flex flex-col">
          <li
            v-for="release in previewReleases"
            :key="release.album_id"
            class="flex items-baseline gap-3 border-b border-line-2 py-2 last:border-b-0"
          >
            <UiBadge v-if="release.release_type" tone="muted">{{
              release.release_type
            }}</UiBadge>
            <span class="min-w-0 flex-1 truncate text-sm">{{
              release.name
            }}</span>
          </li>
        </ul>
      </template>
      <template #footer>
        <UiButton variant="secondary" @click="closePreview">
          {{ t('common.close') }}
        </UiButton>
        <UiButton
          v-if="!previewError && !previewLoading"
          variant="primary"
          icon="retry"
          @click="checkFromPreview"
        >
          {{ t('monitor.checkNow') }}
        </UiButton>
      </template>
    </UiModal>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useLocalStorage } from '@vueuse/core'
import AppIcon from '/src/components/ui/AppIcon.vue'
import CoverArt from '/src/components/ui/CoverArt.vue'
import UiButton from '/src/components/ui/UiButton.vue'
import UiBadge from '/src/components/ui/UiBadge.vue'
import UiChips from '/src/components/ui/UiChips.vue'
import UiEmpty from '/src/components/ui/UiEmpty.vue'
import UiIconButton from '/src/components/ui/UiIconButton.vue'
import UiMenu from '/src/components/ui/UiMenu.vue'
import UiModal from '/src/components/ui/UiModal.vue'
import UiProgress from '/src/components/ui/UiProgress.vue'
import UiSelect from '/src/components/ui/UiSelect.vue'
import UiSkeleton from '/src/components/ui/UiSkeleton.vue'
import UiTabs from '/src/components/ui/UiTabs.vue'
import PageHeader from '/src/components/library/PageHeader.vue'
import ReleaseFilters from '/src/components/monitor/ReleaseFilters.vue'
import WatchEditDialog from '/src/components/monitor/WatchEditDialog.vue'
import WatchSourceBadge from '/src/components/monitor/WatchSourceBadge.vue'
import { intervalOptions } from '/src/components/monitor/intervals'
import API from '/src/model/api'
import monitorAPI from '/src/model/monitor'
import { useUi } from '/src/model/ui'
import { artistPhotoSource } from '/src/lib/artistPhotoProxy'
import { timeAgo } from '/src/lib/format'
import {
  CHECK_DONE_PHASES,
  applyCheckEvent,
  checkToast,
  isChecking,
} from '/src/lib/monitorCheck'
import {
  WATCH_SORT_KEYS,
  countWatches,
  filterWatches,
  nextDueLabel,
  sortWatches,
  RELEASE_TYPES,
  releaseFilterSummary,
  watchKind,
  watchKindOfUrl,
} from '/src/lib/watches'
import { useI18n } from '/src/i18n'
import { friendlyError } from '/src/lib/errors'
import {
  clearSelection,
  pruneSelection,
  selectMany,
  selectRange,
  selectedItems,
  toggleId,
} from '/src/lib/monitorSelection'

const { t, locale } = useI18n()
const ui = useUi()
const route = useRoute()
const router = useRouter()

const items = ref([])
const loading = ref(false)
const adding = ref(false)
// Per tab, so switching tabs keeps what was typed in each.
const newUrl = reactive({ playlist: '', artist: '' })
const addError = reactive({ playlist: '', artist: '' })
const wrongKind = ref(null)
const newInterval = ref(360)
// A new artist watch's filters (the artists tab's form).
const newReleaseTypes = ref([...RELEASE_TYPES])
const newOnly = ref(false)
// Live check state, driven by the server's ``monitor_check`` WS events:
// watch id -> {phase, done, total, startedAt, name}. A click starts a
// local entry so the row reacts at once, then the events take over and
// an ``end`` (or ``error``) closes it.
const checkState = ref({})
// Ticks every second so the elapsed/ETA labels stay current while a
// check runs.
const nowTick = ref(Date.now())
let ticking = null

function startCheck(item) {
  checkState.value = {
    ...checkState.value,
    [item.id]: {
      phase: 'progress',
      done: 0,
      total: null,
      name: item.name,
      startedAt: Date.now(),
      local: true,
    },
  }
  setTimeout(() => {
    const st = checkState.value[item.id]
    // The server's own events never arrived: say so and drop the stub.
    if (st && st.local) {
      ui.toast(t('monitor.checkTimeout'), { kind: 'error' })
      endCheck(item.id)
    }
  }, 15000)
}

function endCheck(id) {
  const next = { ...checkState.value }
  delete next[id]
  checkState.value = next
}

function handleCheckEvent(data) {
  const next = applyCheckEvent(checkState.value, data)
  // Same object back: not a check event, so nothing to announce or close.
  if (next === checkState.value) return
  checkState.value = next
  const st = next[data.id]
  if (CHECK_DONE_PHASES.includes(st.phase)) {
    setTimeout(() => endCheck(data.id), 2500)
  }
}

const checking = computed(
  () =>
    new Set(
      Object.entries(checkState.value)
        .filter(([, st]) => isChecking(st))
        .map(([id]) => Number(id))
    )
)

function progressFor(item) {
  return checkState.value[item.id]
}

function progressPercent(item) {
  const st = progressFor(item)
  if (!st || !st.total) return 0
  return Math.round((st.done * 100) / st.total)
}

function formatElapsed(totalSeconds) {
  const m = Math.floor(totalSeconds / 60)
  const s = totalSeconds % 60
  return m ? `${m}:${String(s).padStart(2, '0')}` : `${s}s`
}

function progressLabel(item) {
  const st = progressFor(item)
  if (!st) return ''
  if (st.phase === 'end') {
    return t('monitor.checkFinished', { count: st.downloaded ?? 0 })
  }
  if (st.phase === 'error') return t('monitor.checkFailed')
  const elapsed = Math.max(
    0,
    Math.floor((nowTick.value - (st.startedAt || nowTick.value)) / 1000)
  )
  if (!st.total) {
    return `${t('monitor.checkStarting')} (${formatElapsed(elapsed)})`
  }
  const done = st.done || 0
  const per = done ? elapsed / done : 0
  const left = Math.max(0, Math.round(per * (st.total - done)))
  return `${st.done}/${st.total} (${formatElapsed(elapsed)} ~${formatElapsed(left)})`
}

watch(checkState, (state) => {
  for (const st of Object.values(state)) {
    // Only the phases that close a row toast; `start`/`progress` don't.
    const announcement = st.announced ? null : checkToast(t, st)
    if (!announcement) continue
    st.announced = true
    ui.toast(announcement.text, { kind: announcement.kind })
    if (st.phase === 'end') load()
  }
  // "Check all" waits for every watch it seeded to report back.
  if (checkingAll.value && !Object.values(state).some((s) => isChecking(s))) {
    checkingAll.value = false
  }
})
const checkingAll = ref(false)
const query = ref('')
const show = ref('all')
const editing = ref(null)
const previewWatch = ref(null)
const previewData = ref(null)
const previewLoading = ref(false)
const previewError = ref('')
const previewTracks = computed(() => previewData.value?.tracks || [])
const previewReleases = computed(() => previewData.value?.releases || [])
const previewEmpty = computed(
  () => !previewTracks.value.length && !previewReleases.value.length
)
const searchInput = ref(null)
const selected = ref(new Set())
const bulkInterval = ref(360)
let selectionAnchor = null
const explainerDismissed = useLocalStorage(
  'downtify-monitor-explainer-dismissed',
  false
)
const sortKey = useLocalStorage('downtify-monitor-sort', 'created_at')
const sortDir = useLocalStorage('downtify-monitor-sort-dir', 'desc')
if (!WATCH_SORT_KEYS.includes(sortKey.value)) sortKey.value = 'created_at'

const counts = computed(() => countWatches(items.value))

// /monitor/playlists and /monitor/artists; plain /monitor opens the tab
// that has something in it.
const tab = computed(() => {
  if (route.params.tab === 'artists') return 'artist'
  if (route.params.tab === 'playlists') return 'playlist'
  return !counts.value.playlist && counts.value.artist ? 'artist' : 'playlist'
})

// Photos saved for the watched artists via the artist page's picker (see
// artist_profile.py), asked for in one call whenever the artists tab opens or
// its list changes. An artist is in here once the lookup has answered for
// them: only then does one with no saved photo get the display-only photo
// from the proxy (see lib/artistPhotoProxy.js) - and if the lookup fails,
// they keep the initials, as before.
const artistPhotos = ref({})
const artistNames = computed(() =>
  items.value.filter((i) => watchKind(i) === 'artist').map((i) => i.name)
)
let photosRequest = 0
watch(
  () => [tab.value, artistNames.value.join('\n')],
  async ([currentTab]) => {
    if (currentTab !== 'artist' || !artistNames.value.length) return
    const request = ++photosRequest
    try {
      const res = await API.getArtistArtBulk(artistNames.value)
      if (request === photosRequest) {
        artistPhotos.value = { ...artistPhotos.value, ...(res.data || {}) }
      }
    } catch {
      // No saved photos known: those artists keep their initials.
    }
  },
  { immediate: true }
)

function artistCover(item) {
  const entry = artistPhotos.value[item.name]
  return artistPhotoSource(item.name, entry, entry !== undefined).cover
}

const tabs = computed(() => [
  {
    id: 'playlist',
    label: t('monitor.filterPlaylists'),
    count: counts.value.playlist,
    to: { name: 'Monitor', params: { tab: 'playlists' } },
  },
  {
    id: 'artist',
    label: t('monitor.filterArtists'),
    count: counts.value.artist,
    to: { name: 'Monitor', params: { tab: 'artists' } },
  },
])

// Wording that depends on the tab.
const copy = computed(() =>
  tab.value === 'artist'
    ? {
        urlLabel: t('monitor.urlLabelArtist'),
        urlPlaceholder: t('monitor.urlPlaceholderArtist'),
        add: t('monitor.watchArtist'),
        explainer: newOnly.value
          ? t('monitor.explainerArtistsNewOnly')
          : t('monitor.explainerArtists'),
        emptyTitle: t('monitor.emptyArtistsTitle'),
        emptyBody: t('monitor.emptyArtistsBody'),
      }
    : {
        urlLabel: t('monitor.urlLabelPlaylist'),
        urlPlaceholder: t('monitor.urlPlaceholderPlaylist'),
        add: t('monitor.watchPlaylist'),
        explainer: t('monitor.explainerPlaylists'),
        emptyTitle: t('monitor.emptyPlaylistsTitle'),
        emptyBody: t('monitor.emptyPlaylistsBody'),
      }
)

const inTab = computed(() => filterWatches(items.value, { kind: tab.value }))
const enabledInTab = computed(() => inTab.value.filter((i) => i.enabled))

const showFilters = computed(() => {
  const paused = inTab.value.filter((i) => !i.enabled).length
  return [
    { id: 'all', label: t('monitor.filterAll'), count: inTab.value.length },
    { id: 'paused', label: t('monitor.filterPaused'), count: paused },
  ].filter((item) => item.id === 'all' || item.count || show.value === item.id)
})

const visible = computed(() =>
  sortWatches(
    filterWatches(items.value, {
      kind: tab.value,
      query: query.value,
      paused: show.value === 'paused',
    }),
    sortKey.value,
    sortDir.value
  )
)

const visibleIds = computed(() => visible.value.map((item) => item.id))
const selectedWatches = computed(() =>
  selectedItems(items.value, selected.value)
)
const allVisibleSelected = computed(
  () =>
    visibleIds.value.length > 0 &&
    visibleIds.value.every((id) => selected.value.has(id))
)
const allSelectedEnabled = computed(
  () =>
    selectedWatches.value.length > 0 &&
    selectedWatches.value.every((item) => item.enabled)
)

watch(visibleIds, (ids) => {
  const pruned = pruneSelection(selected.value, ids)
  if (pruned.size !== selected.value.size) selected.value = pruned
})

const sortOptions = computed(() => [
  { value: 'created_at', label: t('monitor.sortAdded') },
  { value: 'name', label: t('monitor.sortName') },
  { value: 'last_checked', label: t('monitor.sortChecked') },
  { value: 'interval_minutes', label: t('monitor.sortInterval') },
  {
    value: 'last_track_count',
    label:
      tab.value === 'artist'
        ? t('monitor.sortReleases')
        : t('monitor.sortSize'),
  },
])

watch(tab, () => {
  query.value = ''
  show.value = 'all'
  wrongKind.value = null
  clearSelected()
})

function clearFilters() {
  query.value = ''
  show.value = 'all'
}

function dismissExplainer() {
  explainerDismissed.value = true
}

function toggleSelected(item, event) {
  const anchor = selectionAnchor
  selectionAnchor = item.id
  selected.value = event?.shiftKey
    ? selectRange(selected.value, visibleIds.value, anchor ?? item.id, item.id)
    : toggleId(selected.value, item.id)
}

function onRowShiftClick(event, item) {
  if (event.target.closest('button, a, input, [role="menuitem"]')) return
  selected.value = selectRange(
    selected.value,
    visibleIds.value,
    selectionAnchor ?? item.id,
    item.id
  )
  selectionAnchor = item.id
}

function toggleAllVisible() {
  selected.value = allVisibleSelected.value
    ? clearSelection()
    : selectMany(selected.value, visibleIds.value)
}

function clearSelected() {
  selected.value = clearSelection()
  selectionAnchor = null
}

async function bulkSetInterval(value) {
  const chosen = selectedWatches.value.slice()
  for (const item of chosen) await update(item, { interval_minutes: value })
  clearSelected()
}

async function bulkToggleEnabled() {
  const enable = !allSelectedEnabled.value
  const chosen = selectedWatches.value.slice()
  for (const item of chosen) await update(item, { enabled: enable })
  clearSelected()
}

async function bulkCheck() {
  const chosen = selectedWatches.value.filter((item) => item.enabled)
  for (const item of chosen) {
    startCheck(item)
    await monitorAPI.checkMonitoredPlaylist(item.id).catch(() => {})
  }
  clearSelected()
}

async function bulkStop() {
  const chosen = selectedWatches.value.slice()
  const ok = await ui.confirm({
    title: t('confirm.stopWatchingTitle', {
      name: t('monitor.selected', { count: chosen.length }),
    }),
    body: t('confirm.stopWatchingBody'),
    confirmLabel: t('monitor.bulkStop'),
    danger: true,
  })
  if (!ok) return
  for (const item of chosen) {
    try {
      await monitorAPI.deleteMonitoredPlaylist(item.id)
      items.value = items.value.filter((i) => i.id !== item.id)
    } catch {
      ui.toast(t('toast.actionFailed'), { kind: 'error' })
    }
  }
  clearSelected()
}

/** open.spotify.com/playlist/… without the scheme and tracking query. */
function displayUrl(url) {
  try {
    const parsed = new URL(url)
    parsed.searchParams.delete('si')
    const search = parsed.searchParams.toString()
    return `${parsed.host}${parsed.pathname}${search ? `?${search}` : ''}`
  } catch {
    return url
  }
}

async function load() {
  loading.value = true
  try {
    const res = await monitorAPI.listMonitoredPlaylists()
    items.value = res.data || []
  } finally {
    loading.value = false
  }
}

function tabRoute(kind) {
  return {
    name: 'Monitor',
    params: { tab: kind === 'artist' ? 'artists' : 'playlists' },
  }
}

async function add() {
  const kind = tab.value
  const url = newUrl[kind].trim()
  addError[kind] = ''
  wrongKind.value = null
  const detected = watchKindOfUrl(url)
  if (detected && detected !== kind) {
    addError[kind] =
      detected === 'artist'
        ? t('monitor.isArtistLink')
        : t('monitor.isPlaylistLink')
    wrongKind.value = detected
    return
  }
  adding.value = true
  try {
    const res = await monitorAPI.addMonitoredPlaylist(
      url,
      newInterval.value,
      kind === 'artist'
        ? { release_types: newReleaseTypes.value, new_only: newOnly.value }
        : {}
    )
    items.value = [res.data, ...items.value]
    newUrl[kind] = ''
    ui.toast(t('toast.watching', { name: res.data.name }), { kind: 'success' })
    explainerDismissed.value = true
    // A link the page couldn't classify turned out to be the other kind.
    if (watchKind(res.data) !== kind) router.push(tabRoute(watchKind(res.data)))
  } catch (err) {
    addError[kind] = friendlyError(t, err, 'monitor.addFailed')
  } finally {
    adding.value = false
  }
}

function moveToOtherTab() {
  const target = wrongKind.value
  const from = tab.value
  newUrl[target] = newUrl[from]
  newUrl[from] = ''
  addError[from] = ''
  wrongKind.value = null
  router.push(tabRoute(target))
}

async function update(item, changes) {
  const before = { ...item }
  Object.assign(item, changes)
  try {
    const res = await monitorAPI.updateMonitoredPlaylist(item.id, changes)
    Object.assign(item, res.data)
  } catch {
    Object.assign(item, before)
    ui.toast(t('toast.actionFailed'), { kind: 'error' })
  }
}

function onSaved(updated) {
  const item = items.value.find((i) => i.id === updated.id)
  if (item) Object.assign(item, updated)
  // A retargeted watch downloads again: refresh its counts shortly.
  setTimeout(load, 4000)
}

async function preview(item) {
  previewWatch.value = item
  previewData.value = null
  previewError.value = ''
  previewLoading.value = true
  try {
    const res = await monitorAPI.previewMonitoredPlaylist(item.id)
    previewData.value = res.data
  } catch {
    previewError.value = t('monitor.previewFailed')
  } finally {
    previewLoading.value = false
  }
}

function closePreview() {
  previewWatch.value = null
  previewData.value = null
  previewError.value = ''
}

function checkFromPreview() {
  if (!previewWatch.value) return
  const item = previewWatch.value
  closePreview()
  check(item)
}

async function check(item) {
  startCheck(item)
  try {
    await monitorAPI.checkMonitoredPlaylist(item.id)
  } catch {
    ui.toast(t('toast.actionFailed'), { kind: 'error' })
    endCheck(item.id)
  }
}

async function checkAll() {
  checkingAll.value = true
  const kind = tab.value
  for (const item of enabledInTab.value) {
    startCheck(item)
    await monitorAPI.checkMonitoredPlaylist(item.id).catch(() => {})
  }
  ui.toast(
    kind === 'artist'
      ? t('monitor.checkingAllArtists')
      : t('monitor.checkingAllPlaylists')
  )
}

async function copyLink(item) {
  try {
    await navigator.clipboard.writeText(item.url)
    ui.toast(t('monitor.linkCopied'), { kind: 'success' })
  } catch {
    ui.toast(t('toast.actionFailed'), { kind: 'error' })
  }
}

async function remove(item) {
  const ok = await ui.confirm({
    title: t('confirm.stopWatchingTitle', { name: item.name }),
    body: t('confirm.stopWatchingBody'),
    confirmLabel: t('monitor.stop'),
    danger: true,
  })
  if (!ok) return
  try {
    await monitorAPI.deleteMonitoredPlaylist(item.id)
    items.value = items.value.filter((i) => i.id !== item.id)
  } catch {
    ui.toast(t('toast.actionFailed'), { kind: 'error' })
  }
}

function menuFor(item) {
  return [
    {
      label: t('monitor.checkNow'),
      icon: 'retry',
      disabled: checking.value.has(item.id),
      action: () => check(item),
    },
    {
      label: t('monitor.preview'),
      icon: 'eye',
      action: () => preview(item),
    },
    {
      label: t('monitor.edit'),
      icon: 'pencil',
      action: () => (editing.value = item),
    },
    {
      label: item.enabled ? t('monitor.pause') : t('monitor.resume'),
      icon: item.enabled ? 'pause' : 'play',
      action: () => update(item, { enabled: !item.enabled }),
    },
    {
      label: t('monitor.copyLink'),
      icon: 'copy',
      action: () => copyLink(item),
    },
    {
      label: t('monitor.openSource'),
      icon: 'arrow-up-right',
      action: () => window.open(item.url, '_blank', 'noopener'),
    },
    { divider: true },
    {
      label: t('monitor.stop'),
      icon: 'trash',
      danger: true,
      action: () => remove(item),
    },
  ]
}

function onKeydown(event) {
  const target = event.target
  const typing =
    target instanceof HTMLElement &&
    (target.tagName === 'INPUT' ||
      target.tagName === 'TEXTAREA' ||
      target.isContentEditable)
  if (event.key === 'Escape' && selected.value.size) {
    clearSelected()
    return
  }
  if (typing) return
  if (event.key === '/') {
    event.preventDefault()
    searchInput.value?.focus()
  } else if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault()
    if (enabledInTab.value.length) checkAll()
  } else if (
    (event.ctrlKey || event.metaKey) &&
    event.key.toLowerCase() === 'a'
  ) {
    event.preventDefault()
    toggleAllVisible()
  }
}

onMounted(() => {
  load()
  API.onMessage(handleCheckEvent)
  window.addEventListener('keydown', onKeydown)
  ticking = setInterval(() => {
    nowTick.value = Date.now()
  }, 1000)
})
onUnmounted(() => {
  if (ticking) clearInterval(ticking)
  window.removeEventListener('keydown', onKeydown)
})
</script>
