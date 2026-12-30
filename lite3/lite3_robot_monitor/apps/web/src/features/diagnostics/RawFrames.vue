<script setup lang="ts">
import { ref, shallowRef } from 'vue'
import { Braces, RefreshCw, Trash2 } from 'lucide-vue-next'
import { request } from '@/shared/api/http'
import { duration } from '@/shared/ui/format'
import { problem } from '@/shared/ui/useToast'
import type { RawFrames as Raw } from '@/shared/api/types'
const history = shallowRef<Raw | null>(null)
const loading = ref(false)
async function load(clear = false) {
  loading.value = true
  try {
    if (clear) await request('/diagnostics/raw', 'DELETE')
    history.value = await request<Raw>('/diagnostics/raw')
  } catch (e) {
    problem(e)
  } finally {
    loading.value = false
  }
}
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2><Braces />原始遥测</h2>
      <div class="inline">
        <button class="btn" :disabled="loading" @click="load()"><RefreshCw :size="14" />读取</button>
        <button
          class="icon"
          title="清空全机调试缓存"
          aria-label="清空全机调试缓存"
          :disabled="loading || !history?.rows.length"
          @click="load(true)"
        >
          <Trash2 :size="16" />
        </button>
      </div>
    </div>
    <p class="muted small">
      仅在 sniff 生效时保留业务报文。点击读取不会启动采集。{{
        history ? '已覆盖 ' + history.overwritten + ' 帧' : ''
      }}
    </p>
    <div v-if="history" class="list">
      <p v-if="!history.rows.length" class="empty">暂无可查看的报文</p>
      <details v-for="row in history.rows" :key="row.code + row.seq">
        <summary>
          {{ row.code }} · #{{ row.seq }} · {{ row.data.length / 2 }} B · 读取时 {{ duration(row.age_ms) }}
        </summary>
        <code>{{ row.data.match(/.{2}/g)?.join(' ') }}</code>
      </details>
    </div>
  </section>
</template>
<style scoped>
.list {
  max-height: 360px;
  overflow: auto;
  margin-top: 10px;
}
details {
  border-top: 1px solid var(--line-2);
  padding: 10px 0;
}
summary {
  cursor: pointer;
  font: 13px var(--mono);
}
code {
  display: block;
  white-space: normal;
  color: var(--sub);
  line-height: 1.6;
  padding: 8px 0;
}
</style>
