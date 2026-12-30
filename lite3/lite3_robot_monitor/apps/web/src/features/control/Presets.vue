<script setup lang="ts">
import type { Preset } from '@/shared/api/types'
defineProps<{ presets: Preset[]; disabled: boolean; enabledNames?: string[]; labels?: Record<string, string> }>()
defineEmits<{ choose: [item: Preset] }>()
</script>
<template>
  <div class="flex wrap">
    <button
      v-for="option in presets"
      :key="option.name"
      class="btn"
      :class="{ safety: option.danger }"
      :title="option.note"
      :disabled="disabled || (enabledNames != null && !enabledNames.includes(option.name))"
      @click="$emit('choose', option)"
    >
      {{ labels?.[option.name] ?? option.name }}
    </button>
  </div>
</template>
