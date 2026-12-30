import { createRouter, createWebHistory } from 'vue-router'
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/monitor' },
    { path: '/monitor', component: () => import('@/pages/MonitorPage.vue') },
    { path: '/video', component: () => import('@/pages/VideoPage.vue') },
    { path: '/control', component: () => import('@/pages/ControlPage.vue') },
    { path: '/console', component: () => import('@/pages/ConsolePage.vue') },
    { path: '/diagnostics', component: () => import('@/pages/DiagnosticsPage.vue') },
    { path: '/:unknown(.*)*', redirect: '/monitor' },
  ],
  scrollBehavior() {
    return { top: 0 }
  },
})
