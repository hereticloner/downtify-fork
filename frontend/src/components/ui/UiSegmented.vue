<template>
  <div
    class="inline-flex h-10 shrink-0 items-stretch border-2 border-line"
    role="radiogroup"
  >
    <button
      v-for="(option, index) in options"
      :key="option.value"
      ref="buttons"
      type="button"
      role="radio"
      :aria-checked="option.value === modelValue"
      :title="option.label"
      :aria-label="option.label"
      :tabindex="index === activeIndex ? 0 : -1"
      class="flex min-w-9 items-center justify-center gap-1.5 border-l-2 border-line px-3 transition-colors duration-100 first:border-l-0"
      :class="
        option.value === modelValue
          ? 'bg-invert text-on-invert'
          : 'bg-transparent text-muted hover:bg-surface-2 hover:text-accent'
      "
      @click="select(option.value, index)"
      @keydown="onKeydown($event, index)"
    >
      <AppIcon v-if="option.icon" :name="option.icon" :size="16" />
      <span v-if="showLabels" class="eyebrow text-current">{{
        option.shortLabel ?? option.label
      }}</span>
    </button>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  options: { type: Array, required: true },
  modelValue: { type: [String, Number], default: '' },
  showLabels: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue'])

const buttons = ref([])
const activeIndex = ref(
  Math.max(
    0,
    props.options.findIndex((option) => option.value === props.modelValue)
  )
)

watch(
  () => props.modelValue,
  (value) => {
    const index = props.options.findIndex((option) => option.value === value)
    if (index >= 0) activeIndex.value = index
  }
)

function select(value, index) {
  activeIndex.value = index
  emit('update:modelValue', value)
}

// Radiogroup convention: arrows and Home/End move focus and the selection
// together, so the visible highlight always matches the announced value.
function onKeydown(event, index) {
  const steps = {
    ArrowLeft: -1,
    ArrowUp: -1,
    ArrowRight: 1,
    ArrowDown: 1,
  }
  let next
  if (event.key in steps) next = index + steps[event.key]
  else if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = props.options.length - 1
  if (next === undefined) return
  event.preventDefault()
  const bounded = Math.min(Math.max(next, 0), props.options.length - 1)
  select(props.options[bounded].value, bounded)
  buttons.value[bounded]?.focus?.()
}
</script>
