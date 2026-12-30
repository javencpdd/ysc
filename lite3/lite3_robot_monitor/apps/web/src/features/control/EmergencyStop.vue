<script setup lang="ts">
import { Octagon } from 'lucide-vue-next'
defineProps<{ disabled: boolean }>()
defineEmits<{ stop: []; estop: [] }>()
</script>
<template>
  <div class="inline">
    <button class="btn safety" :disabled="disabled" @click="$emit('stop')">停止并释放</button>
    <button class="btn danger" :disabled="disabled" @click="$emit('estop')">
      <Octagon :size="16" />急停锁定
    </button>
  </div>
</template>
