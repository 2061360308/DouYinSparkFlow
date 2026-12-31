<template>
  <div v-if="visible && !minimized" class="bw-backdrop" />
  <div
    v-if="visible && !minimized"
    class="bw-window"
    :class="{ 'is-max': maximized }"
    :style="windowStyle"
  >
    <div class="bw-titlebar" @mousedown="startDrag">
      <span class="bw-title">{{ session.title }} - 浏览器</span>
      <div class="bw-controls">
        <button class="bw-btn" type="button" title="最小化" @mousedown.stop @click.stop="minimize">
          <Minus :size="14" />
        </button>
        <button
          class="bw-btn"
          type="button"
          :title="maximized ? '还原' : '最大化'"
          @mousedown.stop
          @click.stop="toggleMaximize"
        >
          <Minimize2 v-if="maximized" :size="14" />
          <Maximize2 v-else :size="14" />
        </button>
        <button class="bw-btn close" type="button" title="关闭浏览器" @mousedown.stop @click.stop="closeWindow">
          <X :size="14" />
        </button>
      </div>
    </div>

    <div
      ref="screenEl"
      class="bw-body"
      tabindex="0"
      @mousedown="onPointerDown"
      @mousemove="onPointerMove"
      @mouseup="onPointerUp"
      @mouseleave="onPointerUp"
      @wheel.prevent="onWheel"
      @keydown="onKeyDown"
      @paste.prevent="onPaste"
      @click="focusScreen"
    >
      <img v-if="frameSrc" :src="frameSrc" class="bw-img" draggable="false" alt="browser" />
      <div v-else class="bw-empty">{{ statusText }}</div>
    </div>

    <div class="bw-resize rz-n" @mousedown.stop.prevent="startResize('n', $event)" />
    <div class="bw-resize rz-s" @mousedown.stop.prevent="startResize('s', $event)" />
    <div class="bw-resize rz-e" @mousedown.stop.prevent="startResize('e', $event)" />
    <div class="bw-resize rz-w" @mousedown.stop.prevent="startResize('w', $event)" />
    <div class="bw-resize rz-ne" @mousedown.stop.prevent="startResize('ne', $event)" />
    <div class="bw-resize rz-nw" @mousedown.stop.prevent="startResize('nw', $event)" />
    <div class="bw-resize rz-se" @mousedown.stop.prevent="startResize('se', $event)" />
    <div class="bw-resize rz-sw" @mousedown.stop.prevent="startResize('sw', $event)" />
  </div>

  <button v-if="visible && minimized" class="bw-restore" type="button" @click="restore">
    恢复浏览器画面
  </button>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { Maximize2, Minimize2, Minus, X } from '@lucide/vue'
import { on, py } from '../api'

const props = defineProps({
  session: { type: Object, required: true },
})

const visible = ref(true)
const minimized = ref(false)
const maximized = ref(false)
const frameSrc = ref('')
const statusText = ref('等待浏览器画面…')
const screenEl = ref(null)
const pos = reactive({ x: 0, y: 0 })
const size = reactive({ w: 960, h: 680 })

let pollTimer = null
let unsubscribe = null
let pointerDown = false
let lastMoveAt = 0
const dragState = { active: false, startX: 0, startY: 0, baseX: 0, baseY: 0 }
const resizeState = { active: false, dir: '', startX: 0, startY: 0, baseX: 0, baseY: 0, baseW: 0, baseH: 0 }

const windowStyle = computed(() => {
  if (maximized.value) {
    return { left: '8px', top: '8px', width: 'calc(100vw - 16px)', height: 'calc(100vh - 16px)' }
  }
  return {
    left: `${pos.x}px`,
    top: `${pos.y}px`,
    width: `${size.w}px`,
    height: `${size.h}px`,
  }
})

function clamp01(n) {
  return Math.min(1, Math.max(0, n))
}

function centerWindow() {
  const vw = typeof window === 'undefined' ? 1280 : window.innerWidth
  const vh = typeof window === 'undefined' ? 800 : window.innerHeight
  size.w = Math.min(960, Math.max(420, vw - 40))
  size.h = Math.min(680, Math.max(300, vh - 40))
  pos.x = Math.max(8, Math.round((vw - size.w) / 2))
  pos.y = Math.max(8, Math.round((vh - size.h) / 2))
}

// -- 截图 / 输入 ----------------------------------------------------------
function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

async function pollFrame() {
  if (!visible.value || minimized.value) return
  try {
    const res = await fetch(
      `api/browser/frame?session=${encodeURIComponent(props.session.id)}`,
      { cache: 'no-store', credentials: 'same-origin' },
    )
    if (res.ok) {
      const data = await res.json()
      if (data?.image) frameSrc.value = `data:image/jpeg;base64,${data.image}`
    }
  } catch (e) {
    /* 画面轮询失败不影响状态/日志 */
  }
  if (visible.value && !minimized.value) pollTimer = setTimeout(pollFrame, 400)
}

function startPolling() {
  stopPolling()
  if (visible.value && !minimized.value) pollTimer = setTimeout(pollFrame, 50)
}

watch(
  () => [visible.value, minimized.value],
  () => {
    if (visible.value && !minimized.value) startPolling()
    else stopPolling()
  },
)

function sendInput(events) {
  if (!visible.value || minimized.value || !props.session?.id || !events.length) return
  fetch('api/input', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    body: JSON.stringify({ session: props.session.id, events }),
  }).catch(() => {})
}

function relPos(e) {
  const el = screenEl.value
  if (!el) return { x: 0, y: 0 }
  const img = el.querySelector('img') || el
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height) return { x: 0, y: 0 }
  return {
    x: clamp01((e.clientX - rect.left) / rect.width),
    y: clamp01((e.clientY - rect.top) / rect.height),
  }
}

function focusScreen() {
  screenEl.value?.focus()
}

function onPointerDown(e) {
  focusScreen()
  pointerDown = true
  const p = relPos(e)
  sendInput([{ type: 'move', ...p }, { type: 'down', ...p, button: 'left' }])
  e.preventDefault()
}

function onPointerMove(e) {
  const now = Date.now()
  if (now - lastMoveAt < 40) return
  lastMoveAt = now
  const p = relPos(e)
  sendInput([{ type: 'move', ...p }])
}

function onPointerUp(e) {
  if (!pointerDown) return
  pointerDown = false
  const p = relPos(e)
  sendInput([{ type: 'up', ...p, button: 'left' }])
}

function onWheel(e) {
  sendInput([{ type: 'wheel', dx: e.deltaX || 0, dy: e.deltaY || 0 }])
}

function onPaste(e) {
  const text = e.clipboardData?.getData('text/plain')
  if (text) sendInput([{ type: 'text', text }])
}

function onKeyDown(e) {
  if (e.key === 'Meta' || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v')) return
  if (e.metaKey && e.key.toLowerCase() === 'a') {
    e.preventDefault()
    sendInput([{ type: 'key', key: 'ControlOrMeta+a', action: 'press' }])
    return
  }
  if (e.metaKey) return
  if (e.key === 'F5' || (e.ctrlKey && e.key.toLowerCase() === 'r')) return
  if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
    sendInput([{ type: 'text', text: e.key }])
  } else {
    sendInput([{ type: 'key', key: e.key, action: 'press' }])
  }
  e.preventDefault()
}

// -- 窗口拖拽 / 缩放 / 最小化 / 最大化 ------------------------------------
function startDrag(e) {
  if (maximized.value) return
  dragState.active = true
  dragState.startX = e.clientX
  dragState.startY = e.clientY
  dragState.baseX = pos.x
  dragState.baseY = pos.y
  document.addEventListener('mousemove', onDragMove)
  document.addEventListener('mouseup', endDrag)
  e.preventDefault()
}

function onDragMove(e) {
  if (!dragState.active) return
  pos.x = dragState.baseX + e.clientX - dragState.startX
  pos.y = dragState.baseY + e.clientY - dragState.startY
}

function endDrag() {
  dragState.active = false
  document.removeEventListener('mousemove', onDragMove)
  document.removeEventListener('mouseup', endDrag)
}

function startResize(dir, e) {
  if (maximized.value) return
  resizeState.active = true
  resizeState.dir = dir
  resizeState.startX = e.clientX
  resizeState.startY = e.clientY
  resizeState.baseX = pos.x
  resizeState.baseY = pos.y
  resizeState.baseW = size.w
  resizeState.baseH = size.h
  document.addEventListener('mousemove', onResizeMove)
  document.addEventListener('mouseup', endResize)
}

function onResizeMove(e) {
  if (!resizeState.active) return
  const dir = resizeState.dir
  const dx = e.clientX - resizeState.startX
  const dy = e.clientY - resizeState.startY
  const MIN_W = 420
  const MIN_H = 300

  let x = resizeState.baseX
  let y = resizeState.baseY
  let w = resizeState.baseW
  let h = resizeState.baseH

  if (dir.includes('e')) w = resizeState.baseW + dx
  if (dir.includes('s')) h = resizeState.baseH + dy
  if (dir.includes('w')) {
    w = resizeState.baseW - dx
    x = resizeState.baseX + dx
  }
  if (dir.includes('n')) {
    h = resizeState.baseH - dy
    y = resizeState.baseY + dy
  }

  // 保证左/上边继续拖动时右/下边不被推走
  if (w < MIN_W) {
    if (dir.includes('w')) x -= MIN_W - w
    w = MIN_W
  }
  if (h < MIN_H) {
    if (dir.includes('n')) y -= MIN_H - h
    h = MIN_H
  }

  pos.x = x
  pos.y = y
  size.w = w
  size.h = h
}

function endResize() {
  resizeState.active = false
  document.removeEventListener('mousemove', onResizeMove)
  document.removeEventListener('mouseup', endResize)
}

function minimize() {
  minimized.value = true
  maximized.value = false
}

function restore() {
  minimized.value = false
  startPolling()
}

function toggleMaximize() {
  maximized.value = !maximized.value
}

async function closeWindow() {
  // 模拟关闭本地浏览器窗口：只关 context，保留会话和日志弹窗
  visible.value = false
  frameSrc.value = ''
  stopPolling()
  try {
    await py('account_close_window', { session: props.session.id })
  } catch (e) {
    /* 会话可能已经结束，忽略 */
  }
}

// -- 事件 ----------------------------------------------------------------
function handleEvent(data) {
  if (!data || data.session !== props.session.id) return
  const kind = data.kind
  const payload = data.data || {}
  if (kind === 'opened') {
    visible.value = true
    minimized.value = false
    frameSrc.value = ''
    statusText.value = '等待浏览器画面…'
    startPolling()
  } else if (kind === 'status') {
    statusText.value = String(payload || '')
  } else if (kind === 'probe') {
    if (payload.running === false) {
      visible.value = false
      frameSrc.value = ''
      stopPolling()
    }
  } else if (kind === 'closed' || kind === 'done') {
    visible.value = false
    stopPolling()
  }
}

onMounted(() => {
  centerWindow()
  unsubscribe = on('browser_event', handleEvent)
  startPolling()
})

onUnmounted(() => {
  stopPolling()
  if (unsubscribe) unsubscribe()
  endDrag()
  endResize()
})
</script>

<style scoped>
.bw-backdrop {
  position: fixed;
  inset: 0;
  z-index: 300;
  background: rgba(0, 0, 0, 0.18);
}

.bw-window {
  position: fixed;
  z-index: 301;
  display: flex;
  flex-direction: column;
  min-width: 420px;
  min-height: 300px;
  background: var(--vg-bg);
  border-radius: 10px;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.28);
  overflow: hidden;
}

.bw-titlebar {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 34px;
  padding: 0 8px 0 12px;
  background: var(--vg-bg-subtle);
  box-shadow: 0 1px 0 0 var(--vg-border);
  user-select: none;
  cursor: move;
  flex: 0 0 auto;
}

.bw-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--vg-fg-2);
}

.bw-controls {
  display: flex;
  align-items: center;
  gap: 2px;
}

.bw-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 24px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: var(--vg-fg-3);
  cursor: pointer;
}

.bw-btn:hover { background: var(--vg-bg-hover); color: var(--vg-fg); }
.bw-btn.close:hover { background: #dc2626; color: #fff; }

.bw-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  background: #0b0b0c;
  outline: none;
  cursor: crosshair;
}

.bw-img {
  display: block;
  width: 100%;
  height: auto;
  user-select: none;
}

.bw-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  min-height: 120px;
  font-size: 12.5px;
  color: #9ca3af;
}

.bw-resize {
  position: absolute;
  z-index: 3;
}

.rz-n {
  top: 0;
  left: 12px;
  right: 12px;
  height: 6px;
  cursor: ns-resize;
}
.rz-s {
  bottom: 0;
  left: 12px;
  right: 12px;
  height: 6px;
  cursor: ns-resize;
}
.rz-e {
  right: 0;
  top: 12px;
  bottom: 12px;
  width: 6px;
  cursor: ew-resize;
}
.rz-w {
  left: 0;
  top: 12px;
  bottom: 12px;
  width: 6px;
  cursor: ew-resize;
}
.rz-ne {
  right: 0;
  top: 0;
  width: 12px;
  height: 12px;
  cursor: nesw-resize;
}
.rz-nw {
  left: 0;
  top: 0;
  width: 12px;
  height: 12px;
  cursor: nwse-resize;
}
.rz-se {
  right: 0;
  bottom: 0;
  width: 12px;
  height: 12px;
  cursor: nwse-resize;
}
.rz-sw {
  left: 0;
  bottom: 0;
  width: 12px;
  height: 12px;
  cursor: nesw-resize;
}

.bw-window.is-max .bw-resize { display: none; }

.bw-restore {
  position: fixed;
  right: 18px;
  bottom: 18px;
  z-index: 302;
  padding: 9px 14px;
  border: none;
  border-radius: 8px;
  background: var(--vg-bg-active);
  color: var(--vg-fg);
  font-size: 12.5px;
  font-weight: 600;
  box-shadow: var(--vg-shadow-pop);
  cursor: pointer;
}

.bw-restore:hover { background: var(--vg-bg-hover); }
</style>
