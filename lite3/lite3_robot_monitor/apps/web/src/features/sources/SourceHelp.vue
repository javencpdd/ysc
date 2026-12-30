<template>
  <details>
    <summary>选源与回退规则</summary>
    <p>
      两路 ROS 同时接收。选择优先级后，首选主话题断流才回退到另一路，两路都无有效主话题才进入
      sniff。首选稳定恢复后会自动切回。手动 sniff 会保持旁路，直到主动改选或状态服务重启。
    </p>
    <p>只有 IMU、里程计或关节话题能维持 ROS 主链路。状态发布器负责补充电量、步态等信息，独立开关。</p>
  </details>
</template>
<style scoped>
details {
  font-size: 12px;
  color: var(--sub);
}
summary {
  cursor: pointer;
  color: var(--teal);
}
p {
  margin-top: 8px;
  line-height: 1.8;
}
</style>
