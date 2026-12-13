import { reactive } from 'vue'

// 全局登录/浏览器会话状态：切换视图时不让会话 UI 随 Accounts 组件卸载而丢失
export const sessionStore = reactive({
  active: null,
  running: false,
})

export function setActiveSession(session) {
  sessionStore.active = session
  sessionStore.running = true
}

export function clearActiveSession() {
  sessionStore.active = null
  sessionStore.running = false
}
