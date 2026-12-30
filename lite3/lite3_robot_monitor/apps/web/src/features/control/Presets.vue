<script setup lang="ts">
import type { Preset } from '@/shared/api/types'
defineProps<{ presets: Preset[]; disabled: boolean }>()
defineEmits<{ choose: [item: Preset] }>()
</script>
<template>
  <details>
    <summary>运动模式与原厂动作</summary>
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
  </details>
</template>
<style scoped>
details {
  font-size: 13px;
  color: var(--sub);
}
summary {
  cursor: pointer;
  margin: 8px 0;
}
</style>
