<template>
  <div class="chat-preview">
    <div class="chat-head">
      <slot name="head" />
    </div>
    <div ref="scroller" class="chat-messages">
      <div class="message-list">
        <MessageBubble
          v-for="(message, index) in messages"
          :key="message.key || message.block_id || index"
          :message="message"
          :emoji-map="emojiMap"
          @contextmenu.prevent="$emit('message-contextmenu', $event, message, index)"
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
})
defineEmits(['message-contextmenu'])
const scroller = ref(null)

function scrollToBottom() {
  nextTick(() => {
    if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
  })
}

watch(() => props.messages.length, scrollToBottom)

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

.empty-chat {
  margin: auto 0;
  padding: 60px 0;
  color: var(--vg-fg-4);
  font-size: 12px;
  text-align: center;
}
</style>
