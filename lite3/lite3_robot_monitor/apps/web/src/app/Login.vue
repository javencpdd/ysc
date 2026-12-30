<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight, LoaderCircle, Eye, EyeOff, LockKeyhole, UserRound } from 'lucide-vue-next'
import Mark from '@/shared/ui/Mark.vue'
import { live, loginIssue, login, bootstrap } from './session'

const name = ref('ops')
const password = ref('')
const reveal = ref(false)
const busy = ref(false)
async function submit(guest = false) {
  if (busy.value) return
  busy.value = true
  try {
    await login(name.value, password.value, guest)
  } finally {
    busy.value = false
    password.value = ''
  }
}
</script>
<template>
  <main class="login-screen">
    <div class="welcome">
      <div class="brand">
        <Mark /><span>Lite3 <b>Robot Monitor</b></span>
      </div>
      <div>
        <div class="overline">ROBOT MONITOR / 02</div>
        <h1>机器人监控台</h1>
        <p>实时遥测、视频监控与双 ROS 话题管理</p>
      </div>
      <div class="device-line">
        <i class="dot" :class="{ ok: live }"></i>{{ live?.robot_id || '主机未连接' }}
      </div>
    </div>
    <form class="login-card" @submit.prevent="submit()">
      <h2>登录设备</h2>
      <p class="muted">使用当前机器人的本地账号</p>
      <label
        >账号
        <div class="input-box">
          <UserRound :size="17" /><input
            id="account"
            v-model.trim="name"
            autocomplete="username"
            required
            placeholder="输入账号"
            maxlength="40"
          /></div
      ></label>
      <label
        >口令
        <div class="input-box">
          <LockKeyhole :size="17" /><input
            id="password"
            v-model="password"
            :type="reveal ? 'text' : 'password'"
            autocomplete="current-password"
            required
            placeholder="输入口令"
            maxlength="128"
          />
          <button
            type="button"
            :aria-label="reveal ? '隐藏口令' : '显示口令'"
            class="icon"
            @click="reveal = !reveal"
          >
            <component :is="reveal ? EyeOff : Eye" :size="18" />
          </button></div
      ></label>
      <p v-if="loginIssue" role="alert" class="bad-text">{{ loginIssue }}</p>
      <button v-if="!live" type="button" class="btn primary" @click="bootstrap">重新连接</button>
      <button v-else class="btn primary" type="submit" :disabled="busy">
        {{ busy ? '正在登录' : '进入监控台'
        }}<component :is="busy ? LoaderCircle : ArrowRight" :class="{ spin: busy }" :size="17" />
      </button>
      <button v-if="live?.allow_guest" type="button" class="btn" :disabled="busy" @click="submit(true)">
        访客只读访问
      </button>
    </form>
  </main>
</template>
<style scoped>
.login-screen {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  width: min(890px, calc(100% - 36px));
  position: absolute;
  inset: 0;
  margin: auto;
  height: fit-content;
  border-radius: 22px;
  overflow: hidden;
  box-shadow: 0 22px 75px #12283e1a;
}
.welcome {
  background: radial-gradient(ellipse at 100% 0%, #245b60, transparent 70%), var(--ink);
  color: white;
  padding: 42px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  position: relative;
  isolation: isolate;
  gap: 46px;
}
.welcome:before {
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(#ffffff08 1px, transparent 1px), linear-gradient(90deg, #ffffff08 1px, transparent 1px);
  background-size: 33px 33px;
  z-index: -1;
}
.welcome h1 {
  font-size: 34px;
  letter-spacing: 0.05em;
  margin: 10px 0 6px;
  color: white;
}
.welcome p,
.device-line {
  color: #bbd2dd;
}
.overline {
  color: var(--mint);
}
.device-line {
  display: flex;
  align-items: center;
  gap: 12px;
  font: 13px var(--mono);
}
.login-card {
  padding: 48px 44px;
  background: white;
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.login-card h2 {
  font-size: 24px;
}
.login-card h2 + p {
  margin-top: -12px;
}
label {
  font-weight: 600;
}
.input-box {
  margin-top: 7px;
  display: flex;
  align-items: center;
  gap: 11px;
  color: var(--sub);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 9px 12px;
}
.input-box:focus-within {
  border-color: var(--teal);
  box-shadow: 0 0 0 3px #139d8a18;
}
.input-box input {
  border: none;
  min-width: 0;
  width: 100%;
  outline: none;
  font-weight: 400;
  padding: 3px 0;
}
.login-card .btn {
  min-height: 45px;
}
@media (max-width: 700px) {
  .login-screen {
    position: relative;
    margin: 26px auto;
    grid-template-columns: 1fr;
    max-width: 440px;
  }
  .welcome {
    padding: 23px;
    gap: 22px;
  }
  .welcome h1 {
    font-size: 26px;
  }
  .welcome .overline,
  .device-line {
    display: none;
  }
  .login-card {
    padding: 28px 24px;
  }
}
</style>
