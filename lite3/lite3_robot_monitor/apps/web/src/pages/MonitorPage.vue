<script setup lang="ts">
import { SlidersHorizontal } from 'lucide-vue-next'
import RobotStatus from '@/features/telemetry/RobotStatus.vue'
import IMUChart from '@/features/telemetry/IMUChart.vue'
import JointPanel from '@/features/telemetry/JointPanel.vue'
import Odometry from '@/features/telemetry/Odometry.vue'
</script>
<template>
  <div class="page">
    <div class="title-row">
      <h1>实时监控</h1>
      <RouterLink to="/console" class="btn"><SlidersHorizontal :size="16" />操作台</RouterLink>
    </div>
    <RobotStatus />
    <div class="sensors"><IMUChart /><Odometry /></div>
    <JointPanel />
  </div>
</template>
<style scoped>
.sensors {
  display: grid;
  grid-template-columns: minmax(0, 1.72fr) minmax(345px, 1fr);
  gap: 18px;
}
@media (max-width: 980px) {
  .sensors {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
}
</style>
