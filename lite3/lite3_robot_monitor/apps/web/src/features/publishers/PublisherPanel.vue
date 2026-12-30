<script setup lang="ts">
import { RadioTower, Info } from 'lucide-vue-next'
import { canManage } from '@/app/session'
import { versions, duration } from '@/shared/ui/format'
import { publishers, pending, pubIssue, toggle } from './usePublishers'
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2><RadioTower />状态发布器</h2>
      <span class="tiny muted">独立启停</span>
    </div>
    <div v-if="pubIssue" class="notice error">{{ pubIssue }}</div>
    <div v-else-if="!publishers" class="empty">读取发布器状态…</div>
    <template v-else>
      <article v-for="v in versions" :key="v">
        <div class="between">
          <div class="inline">
            <b>{{ v.toUpperCase() }}</b>
            <span
              :class="[
                'tag',
                publishers[v].state === 'running'
                  ? 'ok'
                  : publishers[v].state === 'error'
                    ? 'bad'
                    : publishers[v].enabled
                      ? 'warn'
                      : '',
              ]"
              >{{ publishers[v].detail }}</span
            >
          </div>
          <button
            class="switch"
            role="switch"
            :aria-label="v.toUpperCase() + ' 状态发布器'"
            :aria-checked="publishers[v].enabled"
            :disabled="pending[v] || !canManage"
            @click="toggle(v)"
          >
            <i></i>
          </button>
        </div>
        <div class="meta">
          累计 {{ publishers[v].sent }} 条<span v-if="publishers[v].enabled">
            · 最近样本 {{ duration(publishers[v].age_ms) }}</span
          >
          <details>
            <summary>{{ Object.keys(publishers[v].topics).length }} 个话题</summary>
            <code v-for="value in publishers[v].topics" :key="value">{{ value }}</code>
          </details>
        </div>
      </article>
    </template>
    <p class="notice">
      <Info />开启对应版本可补充状态、步态、电量等数据。退出网页后继续发布，发布服务重启后两路关闭。
    </p>
  </section>
</template>
<style scoped>
article {
  margin-bottom: 13px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line-2);
}
article b {
  font: 600 16px var(--mono);
}
.switch {
  width: 43px;
  min-width: 43px;
  height: 25px;
  border-radius: 20px;
  background: #9baab7;
  padding: 3px;
  justify-content: start;
}
.switch i {
  width: 19px;
  height: 19px;
  border-radius: 50%;
  background: white;
  transition: transform 0.16s;
}
.switch[aria-checked='true'] {
  background: var(--teal);
}
.switch[aria-checked='true'] i {
  transform: translateX(18px);
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  align-items: baseline;
  color: var(--sub);
  margin-top: 6px;
  font-size: 12px;
}
details {
  margin-left: auto;
  text-align: right;
}
summary {
  cursor: pointer;
  color: var(--teal);
}
code {
  display: block;
  line-height: 1.8;
}
.notice {
  font-size: 12px;
}
</style>
