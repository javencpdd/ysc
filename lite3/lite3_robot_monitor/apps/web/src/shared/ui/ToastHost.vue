<script setup lang="ts">
import { CheckCircle2, AlertTriangle, X } from 'lucide-vue-next'
import { useToast } from './useToast'
const toast = useToast()
</script>
<template>
  <Transition
    ><div v-if="toast" :class="['toast', toast.kind]" role="status">
      <component :is="toast.kind === 'error' ? AlertTriangle : CheckCircle2" :size="18" />{{ toast.text }}
      <button class="icon" aria-label="关闭提示" @click="toast = null"><X :size="16" /></button></div
  ></Transition>
</template>
