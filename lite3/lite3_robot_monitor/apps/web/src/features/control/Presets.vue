<script setup lang="ts">
import type { Preset } from '@/shared/api/types'
defineProps<{ presets: Preset[]; disabled: boolean }>()
const emit = defineEmits<{ choose: [name: string] }>()
function choose(item: Preset) {
  if (window.confirm('确认向当前机器人发送“' + item.name + '”？请先确认现场安全。 ' + item.note))
    emit('choose', item.name)
}
</script>
<template>
  <details>
    <summary>预置动作 · {{ presets.length }} 项</summary>
    <div class="flex wrap">
      <button
        v-for="option in presets"
        :key="option.name"
        class="btn"
        :class="{ safety: option.danger }"
        :title="option.note"
        :disabled="disabled"
        @click="choose(option)"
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
