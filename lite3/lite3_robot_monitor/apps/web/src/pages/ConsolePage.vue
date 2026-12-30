<script setup lang="ts">
import { canManage } from '@/app/session'
import RobotStatus from '@/features/telemetry/RobotStatus.vue'
import SourceSelector from '@/features/sources/SourceSelector.vue'
import PublisherPanel from '@/features/publishers/PublisherPanel.vue'
import OperatorLease from '@/features/control/OperatorLease.vue'
import ClockPanel from '@/features/clock/ClockPanel.vue'
</script>
<template>
  <div class="page">
    <div class="title-row">
      <h1>操作台</h1>
      <p>
        {{
          canManage ? '切换来源和发布器会影响所有页面与外部订阅者。' : '当前账号只能查看选源与发布器设置。'
        }}
      </p>
    </div>
    <RobotStatus />
    <div class="grid2"><SourceSelector /><PublisherPanel /></div>
    <OperatorLease />
    <ClockPanel />
  </div>
</template>
