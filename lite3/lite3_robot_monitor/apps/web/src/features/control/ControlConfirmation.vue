<script setup lang="ts">
import { onMounted, ref } from 'vue'

defineProps<{ detail: string; label: string; disabled: boolean }>()
defineEmits<{ cancel: []; confirm: [] }>()

const panel = ref<HTMLElement>()
onMounted(() => panel.value?.focus())
</script>

<template>
  <div ref="panel" class="notice warn confirmation" role="group" aria-label="确认运动操作" tabindex="-1">
    <p role="status">{{ detail }}</p>
    <div class="flex wrap">
      <button class="btn" @click="$emit('cancel')">取消</button>
      <button class="btn primary" :disabled="disabled" @click="$emit('confirm')">{{ label }}</button>
    </div>
  </div>
</template>

<style scoped>
.confirmation {
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
}
</style>
