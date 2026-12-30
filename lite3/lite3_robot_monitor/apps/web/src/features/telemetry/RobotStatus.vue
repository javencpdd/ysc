<script setup lang="ts">
import { computed } from 'vue'
import { Activity, BatteryMedium, Footprints, Info, Radio, ChevronRight } from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import HoverTip from '@/shared/ui/HoverTip.vue'
import { active, fields, connected, age } from './snapshot'
import { publishers } from '@/features/publishers/usePublishers'
import { duration, fmt, sourceName, qualityName } from '@/shared/ui/format'
import { canManage } from '@/app/session'

const route = useRoute()
const status = computed(() => fields.value?.basic_state)
const gait = computed(() => fields.value?.gait_state)
const battery = computed(() => fields.value?.battery.value)
const pub = computed(() =>
  active.value === 'ros1' || active.value === 'ros2' ? publishers.value?.[active.value] : null,
)
const origin = computed(() =>
  status.value?.origin === 'inferred_0x0901'
    ? '兼容话题'
    : active.value === 'sniff'
      ? '旁路遥测'
      : '状态话题',
)
const explanation = computed(() => {
  if (status.value?.quality === 'fresh') return ''
  if (!active.value) return '正在等待 ROS 主话题，尚未确定数据来源。'
  if (active.value === 'sniff') return '旁路正在等待 0x0901 综合状态，请在诊断页检查采集服务。'
  const ros = sourceName(active.value)
  if (pub.value?.state === 'error') return ros + ' 状态发布失败，' + pub.value.detail + '。'
  if (pub.value?.enabled) return ros + ' 状态发布器已开启，' + pub.value.detail + '。正在等待新鲜状态话题。'
  if (pub.value)
    return (
      ros +
      ' 状态发布器已关闭。' +
      (canManage.value
        ? '在操作台开启 ' + ros + ' 发布器，即可补充状态、步态与电量。'
        : '请联系运维人员开启对应发布器，补充状态、步态与电量。')
    )
  return '暂未收到 ' + ros + ' 的补充状态，请检查发布器和话题。'
})
function flag(value: boolean | null | undefined, yes = '开启', no = '关闭') {
  return value == null ? '—' : value ? yes : no
}
function range(value: number | undefined) {
  return value == null || value < 0 ? '—' : fmt(value) + ' m'
}
const markers = computed(() => {
  const f = fields.value
  return [
    ['动作', f?.motion_state.value ?? '—'],
    ['回零', flag(f?.zero_position_flag.value, '已完成', '未完成')],
    ['语音控制', flag(f?.is_voice_ctrl_enable.value)],
    ['外力平衡', flag(f?.is_robot_need_move.value, '需调整', '稳定')],
    ['首次开启', flag(f?.is_after_first_start.value, '是', '否')],
    ['前 / 后超声', range(f?.ultrasound.value?.forward) + ' / ' + range(f?.ultrasound.value?.backward)],
  ]
})
</script>
<template>
  <section class="overview panel" aria-label="机器人状态">
    <div class="cards">
      <article>
        <div class="stat-label"><Radio />主数据源</div>
        <div class="stat-value">
          {{ sourceName(active) }}
          <span :class="['tag', connected ? 'ok' : 'warn']">{{ connected ? '接收中' : '待连接' }}</span>
        </div>
        <small>最新主样本　{{ duration(age) }}</small>
      </article>
      <article>
        <div class="stat-label">
          <Activity />当前状态
          <HoverTip label="查看状态来源">
            <template v-if="status?.quality === 'fresh'">
              {{ sourceName(active) }} · {{ status.topic }}<br />
              状态码 {{ fields?.basic_state_code.value }} · 步态码 {{ fields?.gait_state_code.value }}<br />
              状态、步态和电量来自同一份综合状态，超过 {{ duration(status.ttl_ms) }} 后清空。
            </template>
            <template v-else>{{ explanation }}</template>
          </HoverTip>
        </div>
        <div class="stat-value" :class="{ wide: (status?.value?.length ?? 0) > 8 }">
          {{ status?.value ?? '—' }}
        </div>
        <small v-if="status?.value" :title="status.topic || ''"
          >{{ origin }} · {{ duration(status.age_ms) }}</small
        >
        <small v-else>补充状态{{ qualityName[status?.quality || 'waiting'] }}</small>
      </article>
      <article>
        <div class="stat-label"><Footprints />当前步态</div>
        <div class="stat-value">{{ gait?.value ?? '—' }}</div>
        <small v-if="gait?.quality === 'fresh' && gait.value === '平地低速'">设备无独立匍匐回报</small>
        <small>AI 步态　{{ fields?.policy_state.value ?? '—' }}</small>
      </article>
      <article>
        <div class="stat-label"><BatteryMedium />电池电量</div>
        <div class="stat-value">
          <span>{{ fmt(battery, 0) }}<span v-if="battery != null" class="unit"> %</span></span>
        </div>
        <div v-if="battery != null" class="battery" :class="{ low: battery < 20 }">
          <div :style="{ width: battery + '%' }"></div>
        </div>
        <small v-else>暂无电源数据</small>
      </article>
    </div>
    <div class="markers" v-if="!explanation">
      <span v-for="[label, value] in markers" :key="label"
        >{{ label }} <strong>{{ value }}</strong></span
      >
    </div>
    <div v-else class="missing">
      <Info :size="16" /><span>{{ explanation }}</span>
      <RouterLink
        v-if="route.path !== '/console' && active !== 'sniff' && canManage"
        to="/console"
        class="inline link"
        >管理发布器 <ChevronRight :size="15"
      /></RouterLink>
    </div>
  </section>
</template>
<style scoped>
.overview {
  padding: 0;
  overflow: hidden;
}
.cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  padding: 21px 0;
}
article {
  padding: 0 clamp(17px, 2.2vw, 34px);
  display: flex;
  flex-direction: column;
  gap: 6px;
  border-right: 1px solid var(--line);
}
article:last-child {
  border: 0;
}
.stat-label {
  color: var(--sub);
  font-size: 13px;
  display: flex;
  align-items: center;
  gap: 9px;
}
.stat-label :deep(svg) {
  color: var(--teal);
  width: 18px;
  height: 18px;
}
.stat-value {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  font-weight: 680;
  font-size: clamp(20px, 1.9vw, 27px);
  line-height: 1.45;
  letter-spacing: -0.015em;
}
.stat-value.wide {
  font-size: clamp(16px, 1.45vw, 21px);
  line-height: 1.6;
}
.unit {
  font-size: 18px;
}
small {
  font-size: 12px;
  min-height: 18px;
}
.battery {
  height: 7px;
  background: #e9eff2;
  margin-block: 6px;
  max-width: 180px;
  border-radius: 6px;
  overflow: hidden;
}
.battery div {
  background: #13a882;
  height: 100%;
  border-radius: 6px;
}
.battery.low div {
  background: #e49029;
}
.markers,
.missing {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  border-top: 1px solid var(--line-2);
  padding: 12px clamp(17px, 2.2vw, 34px);
  column-gap: 23px;
  row-gap: 6px;
  background: #fbfcfe;
  color: var(--sub);
  font-size: 12px;
}
.markers span {
  display: inline-flex;
  gap: 9px;
  align-items: center;
  white-space: nowrap;
}
.markers strong {
  color: var(--text);
  font-size: 13px;
  font-weight: 550;
}
.markers strong.bad-text {
  color: var(--red);
}
.missing {
  column-gap: 9px;
  background: #f3f9fc;
  font-size: 13px;
}
.missing > svg {
  color: #39769e;
}
.missing > a {
  margin-left: auto;
}
.missing span {
  flex: 1 1 230px;
}
@media (max-width: 760px) {
  .cards {
    grid-template-columns: repeat(2, 1fr);
    row-gap: 20px;
    padding: 16px 0;
  }
  .stat-value {
    font-size: 21px;
  }
  article {
    gap: 4px;
  }
  article:nth-child(2n) {
    border-right: none;
  }
  .missing {
    padding: 11px 16px;
  }
  .markers {
    column-gap: 14px;
  }
}
@media (max-width: 430px) {
  article {
    padding-inline: 14px;
  }
  .stat-value {
    font-size: 19px;
    gap: 5px;
  }
  small {
    font-size: 11px;
  }
  .tag {
    padding: 3px 6px;
    font-size: 11px;
  }
}
</style>
