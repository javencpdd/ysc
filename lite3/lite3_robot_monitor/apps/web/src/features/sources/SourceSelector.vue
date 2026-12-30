<script setup lang="ts">
import { Route, ArrowRight } from 'lucide-vue-next'
import { canManage } from '@/app/session'
import { duration, versions, sourceName } from '@/shared/ui/format'
import SourceHelp from './SourceHelp.vue'
import { useSources } from './useSources'
import { modes } from './labels'
const { choice, health, busy, issue, select } = useSources()
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2><Route />遥测来源</h2>
      <span class="tiny muted">全机共享</span>
    </div>
    <div class="segments">
      <button
        v-for="[key, label] in modes"
        :key="key"
        :data-mode="key"
        :disabled="!canManage || busy || !choice"
        :aria-pressed="choice?.preferred === key"
        @click="select(key)"
      >
        {{ label }}
      </button>
    </div>
    <div v-if="issue" class="notice error">{{ issue }}</div>
    <template v-if="choice">
      <div class="choice">
        <span class="muted">当前生效</span><strong>{{ sourceName(choice.active) }}</strong
        ><span>{{ choice.reason }}</span>
      </div>
      <div v-if="choice.preferred !== 'sniff'" class="order">
        <span>回退顺序</span>
        <template v-for="(k, i) in [...choice.order, 'sniff']" :key="k">
          <ArrowRight v-if="i" :size="13" /><b :class="{ current: k === choice.active }">{{
            sourceName(k)
          }}</b>
        </template>
      </div>
      <div class="candidates">
        <div v-for="v in versions" :key="v" class="flex">
          <b>{{ v.toUpperCase() }}</b>
          <i :class="['dot', choice.candidates[v].fresh ? 'ok' : 'warn']"></i>
          <span>{{
            choice.candidates[v].fresh
              ? '主话题正常'
              : health?.services[v + '-bridge']?.state === 'ready'
                ? '主话题已过期'
                : health?.services[v + '-bridge']?.detail || '未收到主话题'
          }}</span>
          <small>{{ duration(choice.candidates[v].age_ms) }}</small>
        </div>
      </div>
    </template>
    <SourceHelp />
  </section>
</template>
<style scoped>
.segments {
  margin-bottom: 18px;
}
.segments button {
  padding: 9px 7px;
  font-size: 13px;
}
.choice,
.order {
  display: flex;
  gap: 12px;
  align-items: center;
  font-size: 13px;
  flex-wrap: wrap;
}
.choice strong {
  font: 600 16px var(--mono);
  color: var(--teal);
}
.choice span:last-child {
  color: var(--sub);
}
.order {
  margin-top: 8px;
  color: var(--sub);
  gap: 9px;
}
.order b {
  font: 13px var(--mono);
}
.order b.current {
  font-weight: 700;
  color: var(--teal);
}
.candidates {
  padding-block: 7px;
  margin-block: 16px;
  border-block: 1px solid var(--line-2);
}
.candidates > div {
  padding: 7px 0;
  font-size: 13px;
}
.candidates b {
  font: 600 13px var(--mono);
  margin-right: 6px;
}
.candidates small {
  margin-left: auto;
  white-space: nowrap;
}
@media (max-width: 415px) {
  .segments {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
  .choice {
    gap: 7px;
  }
}
</style>
