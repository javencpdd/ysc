import type { Mode } from '@/shared/api/types'

const labels = { auto: '自动', ros1: 'ROS1 优先', ros2: 'ROS2 优先', sniff: '手动 sniff' } satisfies Record<
  Mode,
  string
>
export const modes = Object.entries(labels) as [Mode, string][]
