<script setup lang="ts">
import type { Preset } from '@/shared/api/types'
defineProps<{ presets: Preset[]; disabled: boolean }>()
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
      :disabled="disabled"
      @click="$emit('choose', option)"
    >
      {{ option.name }}
    </button>
  </div>
</template>
