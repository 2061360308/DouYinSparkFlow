<template>
  <div class="chat-preview">
    <div v-if="$slots.head" class="chat-head">
      <slot name="head" />
    </div>
    <div ref="scroller" class="chat-messages">
      <div class="message-list">
        <MessageBubble
          v-for="(message, index) in messages"
          :key="message.key || message.block_id || index"
          :message="message"
          :emoji-map="emojiMap"
          :draggable="sortable ? 'true' : undefined"
          :title="sortable ? '拖动调整顺序，右击编辑、筛选或删除' : undefined"
          :class="{ 'is-dragging': dragIndex === index, 'is-drag-over': dragOverIndex === index && dragIndex !== index }"
          @dragstart="onDragStart($event, index)"
          @dragover="onDragOver($event, index)"
          @dragleave="onDragLeave(index)"
          @drop="onDrop($event, index)"
          @dragend="resetDrag"
          @contextmenu.prevent="emit('message-contextmenu', $event, message, index)"
          @expr-toggle="emit('expr-toggle', $event)"
          @warning-open="emit('warning-open', $event)"
        />
      </div>
      <div v-if="!messages.length" class="empty-chat">还没有消息</div>
    </div>
  </div>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue'
import MessageBubble from './MessageBubble.vue'

const props = defineProps({
  messages: { type: Array, default: () => [] },
  emojiMap: { type: Object, default: () => ({}) },
  sortable: { type: Boolean, default: false },
})
const emit = defineEmits(['message-contextmenu', 'message-reorder', 'expr-toggle', 'warning-open'])
const scroller = ref(null)
const dragIndex = ref(-1)
const dragOverIndex = ref(-1)

function scrollToBottom() {
  nextTick(() => {
    if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
  })
}

function onDragStart(event, index) {
  if (!props.sortable) return
  dragIndex.value = index
  dragOverIndex.value = index
  if (!event.dataTransfer) return
  event.dataTransfer.effectAllowed = 'move'
  try {
    event.dataTransfer.setData('text/plain', String(index))
  } catch (e) {
    // 部分环境不允许写入拖拽数据，排序仍依赖内部状态。
  }
}

function onDragOver(event, index) {
  if (!props.sortable || dragIndex.value < 0) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  if (dragOverIndex.value !== index) dragOverIndex.value = index
}

function onDragLeave(index) {
  if (dragOverIndex.value === index) dragOverIndex.value = dragIndex.value
}

function resetDrag() {
  dragIndex.value = -1
  dragOverIndex.value = -1
}

function onDrop(event, index) {
  if (!props.sortable || dragIndex.value < 0) return
  event.preventDefault()
  const from = dragIndex.value
  resetDrag()
  if (from !== index) emit('message-reorder', from, index)
}

watch(() => props.messages.length, scrollToBottom)
watch(() => props.messages, resetDrag)

defineExpose({ scrollToBottom })
</script>

<style scoped>
.chat-preview {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  overflow: hidden;
  border-radius: 12px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.chat-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 0 0 auto;
  min-height: 42px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--vg-border-soft);
  background: var(--vg-bg);
  color: var(--vg-fg);
}

.chat-messages {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 0 16px;
  background: #f7f8fa;
  scrollbar-width: thin;
}

.message-list {
  display: flex;
  flex-direction: column;
  margin-top: auto;
}

.message-list :deep(.message-row[draggable='true']) {
  cursor: grab;
}

.message-list :deep(.message-row[draggable='true']:active) {
  cursor: grabbing;
}

.message-list :deep(.message-row.is-dragging) {
  opacity: 0.4;
}

.message-list :deep(.message-row.is-drag-over) {
  border-radius: 8px;
  background: rgba(59, 130, 246, 0.08);
  box-shadow: inset 0 0 0 1px rgba(59, 130, 246, 0.35);
}

.empty-chat {
  margin: auto 0;
  padding: 60px 0;
  color: var(--vg-fg-4);
  font-size: 12px;
  text-align: center;
}
</style>
