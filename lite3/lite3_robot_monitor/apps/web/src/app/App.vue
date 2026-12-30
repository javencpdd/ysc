<script setup lang="ts">
import { computed, onMounted, onUnmounted, provide, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import {
  Activity,
  Video,
  Gamepad2,
  SlidersHorizontal,
  RadioTower,
  LogOut,
  LoaderCircle,
} from 'lucide-vue-next'
import { bootstrap, loading, user, canManage, logout, roleName } from './session'
import { startFeed, link, connected, hz, active } from '@/features/telemetry/snapshot'
import { pollPublishers } from '@/features/publishers/usePublishers'
import { controlSessionKey, useControlSession } from '@/features/control/ControlSession'
import { fmt, sourceName } from '@/shared/ui/format'
import Mark from '@/shared/ui/Mark.vue'
import ToastHost from '@/shared/ui/ToastHost.vue'
import Login from './Login.vue'

const route = useRoute(),
  router = useRouter()
const onControl = computed(() => route.path === '/control')
const motion = useControlSession(
  onControl,
  computed(() => user.value !== null),
)
provide(controlSessionKey, motion)
const retainedControl = computed(() => motion.owned.value && !onControl.value)
const tabs = computed(() => [
  { to: '/monitor', name: '实时监控', icon: Activity },
  ...(user.value?.video ? [{ to: '/video', name: '视频监控', icon: Video }] : []),
  { to: '/control', name: '运动控制', icon: Gamepad2 },
  { to: '/console', name: '操作台', icon: SlidersHorizontal },
  ...(canManage.value ? [{ to: '/diagnostics', name: '诊断', icon: RadioTower }] : []),
])
const linkText = computed(() =>
  link.value === 'up'
    ? connected.value
      ? '遥测在线'
      : '等待主话题'
    : { waiting: '正在连接', down: '连接断开', error: '状态不可用' }[link.value],
)
let close = () => {}
watch(user, (item) => {
  close()
  if (!item) return
  const stopFeed = startFeed(item.robot_id)
  const stopPoll = pollPublishers()
  close = () => {
    stopFeed()
    stopPoll()
  }
})
// Session restoration may finish before a lazily loaded deep link resolves.
watch([user, () => route.path], () => {
  if (route.matched.length && user.value && !tabs.value.some((t) => t.to === route.path))
    void router.replace('/monitor')
})
onMounted(bootstrap)
onUnmounted(() => close())
</script>
<template>
  <div v-if="loading" class="initial"><LoaderCircle class="spin" />正在连接设备</div>
  <Login v-else-if="!user" />
  <template v-else>
    <header class="topbar">
      <div class="shell navbar">
        <RouterLink to="/monitor" class="brand" aria-label="Lite3 监控首页"
          ><Mark /><span>Lite3 <b>Robot Monitor</b></span></RouterLink
        >
        <nav aria-label="主菜单">
          <RouterLink v-for="t in tabs" :key="t.to" :to="t.to"
            ><component :is="t.icon" :size="17" />{{ t.name }}</RouterLink
          >
        </nav>
        <div class="identity">
          <span
            >{{ user.name }}<small>{{ roleName }}</small></span
          ><button class="icon" aria-label="退出登录" title="退出登录" @click="logout">
            <LogOut :size="18" />
          </button>
        </div>
      </div>
    </header>
    <section class="linkbar">
      <div class="shell flex">
        <strong>{{ user.robot_id }}</strong><span class="line"></span>
        <span class="inline"
          ><i class="dot" :class="connected ? 'ok' : link === 'down' ? 'bad' : 'warn'"></i
          >{{ linkText }}</span
        >
        <span class="link-stat"
          >当前来源 <strong>{{ sourceName(active) }}</strong></span
        >
        <span class="link-stat desktop"
          >页面更新 <strong>{{ fmt(hz, 1) }} Hz</strong></span
        >
        <span class="spacer"></span>
        <span class="build desktop" :title="user.build">{{
          user.build === 'dev' ? '开发环境' : user.build
        }}</span>
      </div>
    </section>
    <main class="shell content">
      <div v-if="retainedControl" class="notice warn flex wrap retained-control">
        <span role="status">控制权已保留</span>
        <button class="btn" @click="motion.act('release')">释放控制权</button>
        <button class="btn safety" @click="motion.act('estop')">急停锁定</button>
      </div>
      <div v-if="link === 'down' || link === 'error'" class="notice error" role="alert">
        遥测连接已中断，正在尝试恢复。过期读数将自动清空。
      </div>
      <RouterView />
    </main>
  </template>
  <ToastHost />
</template>
<style scoped>
.retained-control {
  margin-bottom: 14px;
  align-items: center;
}
.initial {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 100vh;
  color: var(--sub);
}
.topbar {
  color: white;
  background: var(--ink);
}
.navbar,
nav,
nav a,
.identity {
  display: flex;
  align-items: center;
}
.navbar {
  min-height: 67px;
  gap: clamp(24px, 5vw, 80px);
}
nav {
  align-self: stretch;
  gap: 10px;
}
nav a {
  font-size: 14px;
  color: #bbccdb;
  height: 100%;
  padding: 0 17px;
  gap: 8px;
  font-weight: 500;
  white-space: nowrap;
  position: relative;
}
nav a:hover {
  background: #ffffff09;
  color: white;
}
nav .router-link-active {
  color: white;
  background: #ffffff08;
}
nav .router-link-active svg {
  color: var(--mint);
}
nav .router-link-active:after {
  content: '';
  position: absolute;
  bottom: 0;
  left: 10px;
  right: 10px;
  height: 3px;
  border-radius: 3px 3px 0 0;
  background: var(--mint);
}
.identity {
  margin-left: auto;
  gap: 17px;
  font-size: 13px;
}
.identity small {
  display: block;
  color: #aec3d4;
  font-size: 11px;
}
.identity .icon {
  color: #adc5d4;
}
.linkbar {
  background: white;
  border-bottom: 1px solid var(--line);
  color: var(--sub);
  font-size: 12px;
}
.linkbar .shell {
  gap: 24px;
  min-height: 40px;
}
.link-stat {
  display: flex;
  gap: 9px;
  align-items: center;
}
.linkbar strong {
  font: 600 13px var(--mono);
  color: var(--text);
}
.line {
  height: 14px;
  width: 1px;
  background: var(--line);
}
.build {
  font: 11px var(--mono);
  color: var(--sub);
}
@media (max-width: 1150px) {
  .navbar {
    gap: 15px;
  }
  nav a {
    padding: 0 12px;
  }
  nav {
    gap: 2px;
  }
  .navbar .brand b {
    display: none;
  }
}
@media (max-width: 870px) {
  .navbar {
    flex-wrap: wrap;
    padding-top: 10px;
    gap: 6px;
  }
  .navbar .brand b {
    display: inline;
  }
  .identity {
    gap: 12px;
  }
  nav {
    order: 3;
    width: 100%;
    height: 45px;
  }
  nav a {
    gap: 5px;
    flex: 1;
    justify-content: center;
    padding: 0;
    font-size: 13px;
  }
  .linkbar .shell {
    gap: 12px;
  }
  .linkbar .desktop {
    display: none;
  }
  .link-stat {
    margin-left: auto;
  }
  .spacer {
    display: none;
  }
}
@media (max-width: 480px) {
  nav a svg {
    display: none;
  }
}
@media (max-width: 370px) {
  .navbar .brand b {
    display: none;
  }
}
</style>
