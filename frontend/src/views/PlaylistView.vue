<template>
  <div class="mx-auto flex w-full max-w-[1680px] flex-col">
    <DetailState
      :loaded="library.loaded.value"
      :found="!!playlist"
      icon="playlist"
      :missing="t('playlists.notFound')"
    >
      <CollectionHero
        :title="playlist.title"
        :kicker="t('playlists.kicker')"
        :covers="playlist.covers"
        :cover="playlist.cover"
        :name="playlist.title"
        :icon="playlist.liked ? 'heart' : 'playlist'"
        :symbol="playlist.liked"
      >
        <template #subtitle>
          <span class="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span
              v-if="batch"
              class="inline-flex items-center gap-1.5 border border-line-2 px-1.5 py-0.5 font-semibold text-fg"
            >
              <AppIcon name="spotify" :size="12" />Spotify
            </span>
            <span>{{ facts }}</span>
          </span>
        </template>
        <template #actions>
          <PlaylistStatus
            v-if="batch?.expected_count"
            :playlist="playlist"
            class="w-full max-w-sm basis-full"
          />
          <PlayButton
            :label="t('actions.playItem', { name: playlist.title })"
            :playing="isThisPlaying"
            :disabled="!playlist.tracks.length"
            @click="togglePlay"
          />
          <UiIconButton
            icon="shuffle"
            :label="t('actions.shuffle')"
            size="lg"
            round
            :disabled="!playlist.tracks.length"
            @click="playlistActions.play(playlist, { shuffled: true })"
          />
          <UiButton
            v-if="batch?.missing_count"
            variant="primary"
            icon="download"
            @click="playlistActions.downloadMissing(playlist)"
          >
            {{ t('playlists.downloadMissing', { count: batch.missing_count }) }}
          </UiButton>
          <UiButton
            v-if="playlist.manual && auth.isAdmin.value"
            variant="secondary"
            icon="plus"
            @click="playlistActions.openAddSongs(playlist)"
          >
            {{ t('playlists.addSongs') }}
          </UiButton>
          <UiButton
            v-if="playlist.manual && auth.isAdmin.value"
            variant="secondary"
            icon="upload"
            :disabled="coverBusy"
            @click="coverPicker?.click()"
          >
            {{ t('playlists.uploadCover') }}
          </UiButton>
          <UiButton
            v-if="
              playlist.manual && auth.isAdmin.value && playlist.explicitCover
            "
            variant="secondary"
            icon="trash"
            :disabled="coverBusy"
            @click="removeCover"
          >
            {{ t('playlists.removeCover') }}
          </UiButton>
          <UiButton
            v-if="playlist.manual && auth.isAdmin.value"
            variant="secondary"
            icon="pencil"
            @click="playlistActions.openRename(playlist)"
          >
            {{ t('playlists.rename') }}
          </UiButton>
          <UiButton
            v-if="playlist.tracks.length"
            variant="secondary"
            icon="zip"
            class="max-sm:hidden"
            @click="actions.downloadZip(playlist.tracks)"
          >
            {{ t('library.downloadZip') }}
          </UiButton>
          <UiMenu :items="menu" :label="t('common.more')" size="lg" />
        </template>
      </CollectionHero>
      <input
        ref="coverPicker"
        type="file"
        accept="image/jpeg,image/png,image/webp"
        class="hidden"
        @change="onCoverSelected"
      />

      <div class="flex flex-col">
        <div
          v-if="playlist.tracks.length || batch?.missing_count"
          class="flex flex-col"
        >
          <!-- Search and filters over the whole playlist: the list below
               only renders the rows on screen, so the browser's own find
               can't see the rest. -->
          <div
            class="flex flex-wrap items-center gap-2 border-b-2 border-line px-3 py-2"
          >
            <label
              class="flex h-9 min-w-0 flex-1 basis-56 items-center gap-2 border-2 border-line bg-surface px-2 focus-within:border-accent sm:max-w-xs"
            >
              <AppIcon name="search" :size="14" class="text-faint" />
              <span class="sr-only">{{ t('playlistSearch.placeholder') }}</span>
              <input
                ref="searchInput"
                v-model="query"
                type="search"
                :placeholder="t('playlistSearch.placeholder')"
                class="h-full min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-faint"
                @keydown.esc="query = ''"
              />
            </label>
            <UiChips
              v-if="views.length > 1"
              v-model="view"
              :items="views"
              class="max-w-full"
            />
            <p
              v-if="filtering"
              class="mono ml-auto text-faint"
              aria-live="polite"
            >
              {{ t('playlistSearch.showing', { count: shown, total }) }}
            </p>
          </div>

          <SelectionBar
            v-if="!isSongView(view) && shownTracks.length"
            :count="selectedCount"
            :total="selectedTotal"
            :zipping="zipping"
            @select-all="selectAll"
            @clear="clear"
            @play="playSelected"
            @enqueue="enqueueSelected"
            @zip="zipSelected"
            @delete="deleteSelected"
            @add-to-playlist="addSelectedToPlaylist"
          />
          <template v-if="isSongView(view)">
            <p
              class="border-b border-line-2 bg-surface-2 px-3 py-2 text-[13px] text-muted"
            >
              {{ t('playlists.missingHint') }}
            </p>
            <ul v-if="loadingMissing" class="flex flex-col">
              <li v-for="n in 4" :key="n">
                <UiSkeleton class="h-14 w-full" />
              </li>
            </ul>
            <ul
              v-else-if="shownSongs.length"
              class="flex flex-col border-b-2 border-line"
            >
              <li
                v-for="(song, i) in shownSongs"
                :key="song.song_id"
                class="flex h-14 items-center gap-3 border-b border-line-2 px-3 transition-colors duration-100 last:border-b-0 hover:bg-surface-2"
              >
                <SongPlayCell
                  :song="song"
                  :index="i"
                  :songs="shownSongs"
                  :context="playlistActions.contextFor(playlist)"
                />
                <CoverArt
                  :src="song.cover_url"
                  :name="song.album_name || song.name"
                  :letter-size="12"
                  class="size-10"
                />
                <div class="min-w-0 flex-1">
                  <p class="truncate text-sm font-semibold">{{ song.name }}</p>
                  <p class="truncate text-[13px] text-muted">
                    {{ (song.artists || []).join(', ') || song.artist }}
                  </p>
                </div>
                <DownloadState :song="song" />
              </li>
            </ul>
            <div v-else class="p-3 sm:p-4">
              <UiEmpty
                icon="search"
                :title="t('playlistSearch.noMatch')"
                :body="t('playlistSearch.noMatchHint')"
              />
            </div>
          </template>
          <template v-else>
            <TrackList
              v-if="shownTracks.length"
              v-model:selected="selected"
              v-model:sort="trackSort"
              :tracks="shownTracks"
              :positions="filtering ? positions : null"
              :context="playlistActions.contextFor(playlist)"
            />
            <div v-else class="p-3 sm:p-4">
              <UiEmpty
                icon="search"
                :title="t('playlistSearch.noMatch')"
                :body="t('playlistSearch.noMatchHint')"
              />
            </div>
          </template>

          <!-- The status line: how much of the tracked playlist is on disk. -->
          <div
            v-if="batch?.expected_count"
            class="flex h-9 items-stretch gap-3 border-y-2 border-line bg-surface-2 px-3"
          >
            <span class="mono flex items-center text-faint">
              {{
                t('playlists.progress', {
                  have: batch.downloaded_count,
                  total: batch.expected_count,
                })
              }}
            </span>
          </div>
        </div>
        <div v-else class="p-3 sm:p-4">
          <UiEmpty
            icon="download"
            :title="t('playlists.nothingYet')"
            :body="
              playlist.manual
                ? t('playlists.nothingYetManualHint')
                : t('playlists.nothingYetHint')
            "
          />
        </div>
      </div>
    </DetailState>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useEventListener, useLocalStorage } from '@vueuse/core'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '/src/components/ui/AppIcon.vue'
import CoverArt from '/src/components/ui/CoverArt.vue'
import UiButton from '/src/components/ui/UiButton.vue'
import UiChips from '/src/components/ui/UiChips.vue'
import UiEmpty from '/src/components/ui/UiEmpty.vue'
import UiIconButton from '/src/components/ui/UiIconButton.vue'
import UiMenu from '/src/components/ui/UiMenu.vue'
import UiSkeleton from '/src/components/ui/UiSkeleton.vue'
import CollectionHero from '/src/components/library/CollectionHero.vue'
import DetailState from '/src/components/library/DetailState.vue'
import PlayButton from '/src/components/library/PlayButton.vue'
import PlaylistStatus from '/src/components/library/PlaylistStatus.vue'
import SelectionBar from '/src/components/library/SelectionBar.vue'
import SongPlayCell from '/src/components/library/SongPlayCell.vue'
import TrackList from '/src/components/library/TrackList.vue'
import DownloadState from '/src/components/search/DownloadState.vue'
import API from '/src/model/api'
import { useLibrary } from '/src/model/library'
import { usePlayer } from '/src/model/player'
import { useAuth } from '/src/model/auth'
import { usePlaylistActions } from '/src/model/playlistActions'
import { useTrackActions } from '/src/model/trackActions'
import { useTrackSelection } from '/src/model/selection'
import { useUi } from '/src/model/ui'
import { useProgressTracker } from '/src/model/download'
import { splitLength } from '/src/lib/format'
import { sortItems } from '/src/lib/library'
import { songDownloadState } from '/src/lib/downloadState'
import {
  filterPlaylistSongs,
  filterPlaylistTracks,
  isSongView,
  providerCounts,
} from '/src/lib/playlistFilter'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const library = useLibrary()
const player = usePlayer()
const auth = useAuth()
const actions = useTrackActions()
const playlistActions = usePlaylistActions()
const ui = useUi()
const tracker = useProgressTracker()
const coverPicker = ref(null)
const coverBusy = ref(false)
const MAX_COVER_BYTES = 10 * 1024 * 1024
const COVER_TYPES = {
  'image/jpeg': true,
  'image/png': true,
  'image/webp': true,
}

const playlist = computed(() =>
  library.findPlaylist(String(route.query.name || ''))
)
const batch = computed(() => playlist.value?.batch || null)

// Track list sorting: the playlist's own order by default; the column
// headers of TrackList sort by title/album/added/duration and the
// choice is remembered like the library's.
const trackSort = useLocalStorage('downtify-playlist-track-sort', {
  key: '',
  dir: 'asc',
})
const sortedTracks = computed(() => {
  const tracks = playlist.value?.tracks || []
  if (!trackSort.value.key) return tracks
  return sortItems(tracks, trackSort.value.key, trackSort.value.dir)
})

// The source playlist's songs that aren't in the library (Spotify
// playlists tracked as a download), fetched when first asked for.
const missing = ref([])
const missingLoaded = ref(false)
const loadingMissing = ref(false)

// ── Search and filters (over every song, not just the rendered rows) ──
const query = ref('')
const view = ref('all')
const searchInput = ref(null)
// {providers, navidrome} from the server (see downtify/file_providers.py).
const details = ref(null)
const providers = computed(() => details.value?.providers || {})
const unmatched = computed(() => details.value?.navidrome?.unmatched || [])

const PROVIDER_LABELS = {
  'youtube-music': 'settings.sourceYtm',
  youtube: 'settings.sourceYt',
  slskd: 'settings.sourceSlskd',
  folder: 'playlistSearch.fromFolders',
  '': 'playlistSearch.unknownSource',
}

function providerLabel(id) {
  return PROVIDER_LABELS[id] !== undefined ? t(PROVIDER_LABELS[id]) : id
}

// Missing songs whose download failed (the queue says so).
const failedSongs = computed(() => {
  tracker.queueVersion.value
  return missing.value.filter((song) => {
    const artist = (song.artists || [])[0] || song.artist
    return (
      songDownloadState(
        tracker.getBySong(song),
        library.hasSong(artist, song.name)
      ) === 'failed'
    )
  })
})

const views = computed(() => {
  const p = playlist.value
  if (!p) return []
  const items = [
    { id: 'all', label: t('playlistSearch.all'), count: p.tracks.length },
  ]
  if (batch.value?.missing_count) {
    items.push({
      id: 'missing',
      label: t('playlistSearch.missing'),
      count: missingLoaded.value
        ? missing.value.length
        : batch.value.missing_count,
    })
  }
  if (failedSongs.value.length) {
    items.push({
      id: 'failed',
      label: t('playlistSearch.failed'),
      count: failedSongs.value.length,
    })
  }
  for (const { id, count } of providerCounts(
    playlist.value?.tracks || [],
    providers.value
  )) {
    items.push({ id: `provider:${id}`, label: providerLabel(id), count })
  }
  if (unmatched.value.length) {
    items.push({
      id: 'navidrome',
      label: t('playlistSearch.notInNavidrome'),
      count: unmatched.value.length,
    })
  }
  return items
})

const shownTracks = computed(() =>
  sortItems(
    filterPlaylistTracks(playlist.value?.tracks || [], {
      query: query.value,
      view: view.value,
      providers: providers.value,
      unmatched: unmatched.value,
    }),
    trackSort.value.key,
    trackSort.value.dir
  )
)
const viewSongs = computed(() =>
  view.value === 'failed' ? failedSongs.value : missing.value
)
const shownSongs = computed(() =>
  filterPlaylistSongs(viewSongs.value, query.value)
)
const filtering = computed(
  () => Boolean(query.value.trim()) || view.value !== 'all'
)
// Where each song sits in the playlist, numbered while filtering so a
// song found by the search shows its real place.
const positions = computed(
  () => new Map((playlist.value?.tracks || []).map((t, i) => [t.file, i + 1]))
)
const shown = computed(() =>
  isSongView(view.value) ? shownSongs.value.length : shownTracks.value.length
)
const total = computed(() =>
  isSongView(view.value)
    ? viewSongs.value.length
    : playlist.value?.tracks.length || 0
)

// A filter whose chip went away (the last failed song was retried, the
// missing ones downloaded) falls back to every song.
watch(views, (items) => {
  if (!items.some((item) => item.id === view.value)) view.value = 'all'
})

watch(view, (next) => {
  if (isSongView(next) && !missingLoaded.value && !loadingMissing.value) {
    loadMissing()
  }
})

async function loadDetails(name) {
  try {
    const res = await API.getPlaylistDetails(name)
    if (String(route.query.name || '') === name) details.value = res.data
  } catch {
    // Only the provider and Navidrome filters need it.
  }
}

// Ctrl/⌘+F searches the playlist; pressed again in the box, it is the
// browser's own find.
useEventListener(window, 'keydown', (event) => {
  if (
    !(event.ctrlKey || event.metaKey) ||
    event.altKey ||
    event.shiftKey ||
    event.key.toLowerCase() !== 'f'
  ) {
    return
  }
  const input = searchInput.value
  if (!input || document.activeElement === input) return
  if (document.querySelector('[aria-modal="true"]')) return
  event.preventDefault()
  input.focus()
  input.select()
})

const selection = useTrackSelection({
  tracks: () => shownTracks.value,
  resetKey: () => String(route.query.name || ''),
  context: () =>
    playlist.value ? playlistActions.contextFor(playlist.value) : null,
})
const {
  selected,
  count: selectedCount,
  total: selectedTotal,
  zipping,
  selectAll,
  clear,
  playSelected,
  enqueueSelected,
  zipSelected,
  deleteSelected,
  addSelectedToPlaylist,
} = selection

const facts = computed(() => {
  const p = playlist.value
  const { hours, minutes } = splitLength(p.duration)
  return [
    t('common.tracks', { count: p.tracks.length || p.fileCount || 0 }),
    p.duration
      ? hours
        ? t('common.lengthHours', { hours, minutes })
        : t('common.lengthMinutes', { minutes })
      : '',
  ]
    .filter(Boolean)
    .join(' · ')
})

const isThisPlaying = computed(
  () =>
    player.isPlaying.value &&
    player.context.value?.type === 'playlist' &&
    player.context.value?.title === playlist.value?.title
)

function togglePlay() {
  if (isThisPlaying.value) player.pause()
  else playlistActions.play(playlist.value)
}

async function refreshCoverContext(name) {
  await library.refreshPlaylists()
  const updated = library.findPlaylist(name)
  const context = player.context.value
  if (
    updated &&
    context?.type === 'playlist' &&
    context.playlistName === name
  ) {
    player.context.value = {
      ...context,
      cover: updated.cover || '',
      covers: updated.covers || [],
    }
  }
}

async function onCoverSelected(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  if (file.size > MAX_COVER_BYTES) {
    ui.toast(t('playlists.coverTooLarge'), { kind: 'error' })
    return
  }
  const contentType = file.type.toLowerCase()
  if (!COVER_TYPES[contentType]) {
    ui.toast(t('playlists.coverInvalid'), { kind: 'error' })
    return
  }
  coverBusy.value = true
  const name = playlist.value.name
  try {
    await API.uploadLibraryPlaylistCover(name, file, contentType)
    await refreshCoverContext(name)
    ui.toast(t('playlists.coverSaved'), { kind: 'success' })
  } catch (error) {
    ui.toast(error?.response?.data?.detail || t('toast.actionFailed'), {
      kind: 'error',
    })
  } finally {
    coverBusy.value = false
  }
}

async function removeCover() {
  coverBusy.value = true
  const name = playlist.value.name
  try {
    await API.removeLibraryPlaylistCover(name)
    await refreshCoverContext(name)
    ui.toast(t('playlists.coverRemoved'), { kind: 'success' })
  } catch (error) {
    ui.toast(error?.response?.data?.detail || t('toast.actionFailed'), {
      kind: 'error',
    })
  } finally {
    coverBusy.value = false
  }
}

const menu = computed(() =>
  playlistActions.menuFor(playlist.value).map((item) =>
    item.icon === 'trash'
      ? {
          ...item,
          action: async () => {
            if (await playlistActions.remove(playlist.value)) {
              router.push({ name: 'Library', params: { tab: 'playlists' } })
            }
          },
        }
      : item
  )
)

async function loadMissing() {
  if (!batch.value) return
  loadingMissing.value = true
  try {
    const res = await API.getPlaylistBatchDetails(
      batch.value.spotify_playlist_id
    )
    missing.value = (res.data?.missing_tracks || []).map((song) => ({
      ...song,
      downtify_playlist_url: batch.value.playlist_url,
    }))
    missingLoaded.value = true
  } catch {
    ui.toast(t('toast.actionFailed'), { kind: 'error' })
  } finally {
    loadingMissing.value = false
  }
}

watch(
  () => String(route.query.name || ''),
  (name) => {
    missing.value = []
    missingLoaded.value = false
    query.value = ''
    view.value = 'all'
    details.value = null
    loadDetails(name)
    library.loadPlaylistTracks(name)
  },
  { immediate: true }
)

// New songs arrive with a provider (and maybe a Navidrome match) of their
// own: refresh what the filters know.
watch(
  () => playlist.value?.fileCount,
  (count, before) => {
    if (playlist.value && before !== undefined && count !== before) {
      loadDetails(playlist.value.name)
    }
  }
)

// The liked songs playlist goes when the last heart is removed: leave the
// page rather than show "not found" for something that was just here.
watch(playlist, (now, before) => {
  if (before?.liked && !now && library.loaded.value) {
    router.replace({ name: 'Library', params: { tab: 'playlists' } })
  }
})
</script>
