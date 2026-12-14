<template>
  <div class="message-row" :class="`kind-${message.kind}`">
    <div class="message-shell">
      <div v-if="message.kind === 'text'" class="bubble text-bubble">
        <template v-for="(part, index) in textParts" :key="index">
          <img
            v-if="part.type === 'emoji'"
            class="inline-emoji"
            :src="part.item.url"
            :alt="part.value"
            :title="part.item.name"
          />
          <span v-else>{{ part.value }}</span>
        </template>
      </div>

      <div v-else-if="message.kind === 'image'" class="image-wrap">
        <img
          v-if="message.preview_url || message.url"
          class="image-message"
          :src="message.preview_url || message.url"
          :alt="message.alt || '图片'"
        />
        <div v-else class="media-placeholder">
          <Image :size="20" />
          <span>图片</span>
        </div>
      </div>

      <div v-else-if="message.kind === 'video'" class="video-card">
        <div class="video-cover">
          <Play :size="28" fill="currentColor" />
        </div>
        <div class="video-info">
          <strong>{{ message.url ? '指定视频' : videoSource }}</strong>
          <span>{{ message.url || '发送时随机选择一条' }}</span>
          <small v-if="(message.tags || []).length">#{{ (message.tags || []).join(' #') }}</small>
        </div>
      </div>

      <div v-else-if="message.kind === 'sticker'" class="sticker-wrap">
        <img
          v-if="message.preview_url"
          class="sticker-message"
          :src="message.preview_url"
          :alt="message.name"
          :title="message.name"
        />
        <span v-else class="sticker-fallback">[{{ message.name }}]</span>
      </div>

      <FilterBadge
        v-if="message.condition_summary || message.condition_expression"
        :summary="message.condition_summary || ''"
        :expression="message.condition_expression || ''"
      />
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Image, Play } from '@lucide/vue'
import FilterBadge from './FilterBadge.vue'

const props = defineProps({
  message: { type: Object, required: true },
  emojiMap: { type: Object, default: () => ({}) },
})

const videoSource = computed(() => ({
  hot: '热门视频',
  liked: '我的喜欢',
}[props.message.video_type] || props.message.video_type || '视频分享'))

const textParts = computed(() => {
  const text = String(props.message.text || '')
  const parts = []
  const pattern = /\[([^\]]+)\]/g
  let cursor = 0
  let match
  while ((match = pattern.exec(text))) {
    if (match.index > cursor) parts.push({ type: 'text', value: text.slice(cursor, match.index) })
    const item = props.emojiMap[match[1]]
    if (item) parts.push({ type: 'emoji', value: match[0], item })
    else parts.push({ type: 'text', value: match[0] })
    cursor = match.index + match[0].length
  }
  if (cursor < text.length) parts.push({ type: 'text', value: text.slice(cursor) })
  if (!parts.length) parts.push({ type: 'text', value: text })
  return parts
})
</script>

<style scoped>
.message-row {
  display: flex;
  justify-content: flex-end;
  padding: 2px 14px;
}

.message-shell {
  position: relative;
  max-width: min(76%, 520px);
}

.text-bubble {
  padding: 8px 11px;
  border-radius: 9px;
  background: #3b82f6;
  color: #fff;
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}

.inline-emoji {
  display: inline-block;
  width: 22px;
  height: 22px;
  margin: 0 1px;
  vertical-align: -5px;
  object-fit: contain;
}

.image-wrap {
  overflow: hidden;
  border-radius: 8px;
}

.image-message {
  display: block;
  max-width: 220px;
  max-height: 220px;
  border-radius: 8px;
  object-fit: cover;
}

.media-placeholder {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 18px;
  border-radius: 8px;
  background: var(--vg-bg-subtle);
  color: var(--vg-fg-3);
  font-size: 12px;
}

.video-card {
  display: flex;
  gap: 10px;
  width: 250px;
  padding: 8px;
  border-radius: 9px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.video-cover {
  display: flex;
  flex: 0 0 76px;
  align-items: center;
  justify-content: center;
  height: 76px;
  border-radius: 6px;
  background: linear-gradient(135deg, #e5e7eb, #cbd5e1);
  color: var(--vg-fg-2);
}

.video-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 3px;
  color: var(--vg-fg);
}

.video-info strong {
  overflow: hidden;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.video-info span {
  overflow: hidden;
  color: var(--vg-fg-3);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.video-info small {
  overflow: hidden;
  color: var(--vg-fg-4);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sticker-wrap {
  min-width: 50px;
}

.sticker-message {
  display: block;
  width: 86px;
  height: 86px;
  object-fit: contain;
}

.sticker-fallback {
  display: inline-block;
  padding: 8px 11px;
  border-radius: 8px;
  background: var(--vg-bg-subtle);
  color: var(--vg-fg-2);
  font-size: 13px;
}
</style>
