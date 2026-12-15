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
            draggable="false"
          />
          <span
            v-else-if="part.type === 'expr'"
            class="expr-token"
            :class="[
              part.labelMode
                ? ['is-label', 'el-tag', 'el-tag--primary', 'el-tag--light', 'el-tag--small']
                : 'is-output',
              { 'is-loading': !part.labelMode && part.loading },
            ]"
            role="button"
            tabindex="0"
            :title="part.labelMode ? '点击查看示例内容' : (part.loading ? '正在加载示例…' : '点击查看标签')"
            @click="toggleExpr(part.exprKey)"
            @keydown.enter.prevent="toggleExpr(part.exprKey)"
            @keydown.space.prevent="toggleExpr(part.exprKey)"
          >
            <template v-if="part.labelMode">{{ part.label }}</template>
            <template v-else>
              <template v-for="(item, itemIndex) in part.children" :key="itemIndex">
                <img
                  v-if="item.type === 'emoji'"
                  class="inline-emoji"
                  :src="item.item.url"
                  :alt="item.value"
                  :title="item.item.name"
                  draggable="false"
                />
                <span v-else>{{ item.value }}</span>
              </template>
            </template>
          </span>
          <span v-else>{{ part.value }}</span>
        </template>
      </div>

      <div v-else-if="message.kind === 'image'" class="image-wrap">
        <img
          v-if="message.preview_url || message.url"
          class="image-message"
          :src="message.preview_url || message.url"
          :alt="message.alt || '图片'"
          draggable="false"
        />
        <div v-else class="media-placeholder">
          <Image :size="20" />
          <span>图片</span>
        </div>
      </div>

      <div v-else-if="message.kind === 'video'" class="video-card">
        <div class="video-cover">
          <Play class="video-play" :size="30" fill="currentColor" stroke-width="0" />
          <div class="video-overlay">
            <strong>{{ videoTitle }}</strong>
            <span
              v-if="visibleVideoTags.length"
              class="video-tags"
              :title="(message.tags || []).join('、')"
            >
              <em v-for="tag in visibleVideoTags" :key="tag">#{{ tag }}</em>
            </span>
          </div>
        </div>
      </div>

      <div
        v-else-if="message.kind === 'warning'"
        class="warning-placeholder"
        role="button"
        tabindex="0"
        title="点击查看报错详情"
        @click.stop="openWarning"
        @keydown.enter.prevent="openWarning"
        @keydown.space.prevent="openWarning"
      >
        <TriangleAlert :size="16" />
        <span class="warning-placeholder-text">
          <strong>{{ message.warning_title || '消息无法显示' }}</strong>
          <small>点击查看报错详情</small>
        </span>
      </div>

      <div v-else-if="message.kind === 'sticker'" class="sticker-wrap">
        <img
          v-if="message.preview_url"
          class="sticker-message"
          :src="message.preview_url"
          :alt="message.name"
          :title="message.name"
          draggable="false"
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
import { Image, Play, TriangleAlert } from '@lucide/vue'
import FilterBadge from './FilterBadge.vue'

const props = defineProps({
  message: { type: Object, required: true },
  emojiMap: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['expr-toggle', 'warning-open'])

function toggleExpr(exprKey) {
  emit('expr-toggle', exprKey)
}

function openWarning() {
  emit('warning-open', props.message.warning_id || '')
}

const videoSource = computed(() => ({
  hot: '热门',
  liked: '喜欢',
}[props.message.video_type] || props.message.video_type || '视频分享'))
const videoTitle = computed(() => (props.message.url ? '指定视频' : videoSource.value))
const visibleVideoTags = computed(() => (props.message.tags || []).slice(0, 3))

function splitEmoji(text) {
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
}

const textParts = computed(() => {
  const rawParts = Array.isArray(props.message.parts) && props.message.parts.length
    ? props.message.parts
    : null
  if (!rawParts) return splitEmoji(String(props.message.text || ''))
  const result = []
  rawParts.forEach((part) => {
    if (part.type === 'expr') {
      result.push({
        type: 'expr',
        exprKey: part.exprKey,
        label: String(part.label || part.expr || ''),
        labelMode: Boolean(part.expanded),
        loading: Boolean(part.loading),
        children: splitEmoji(String(part.text ?? '')),
      })
      return
    }
    result.push(...splitEmoji(String(part.text ?? part.value ?? '')))
  })
  if (!result.length) result.push({ type: 'text', value: String(props.message.text || '') })
  return result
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

.expr-token {
  cursor: pointer;
}

.expr-token.is-output {
  display: inline;
  padding: 0;
  border-radius: 3px;
  background: transparent;
  color: inherit;
  transition: background-color 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
}

.expr-token.is-output:hover {
  background: rgba(255, 255, 255, 0.22);
  box-shadow: 0 0 0 2px rgba(255, 255, 255, 0.22);
  color: #fff;
}

.expr-token.is-loading {
  cursor: progress;
  opacity: 0.78;
}

.expr-token.is-label {
  display: inline-flex;
  align-items: center;
  margin: 0 2px;
  padding: 0 7px;
  user-select: none;
  vertical-align: middle;
}

.expr-token:focus-visible {
  outline: 2px solid rgba(255, 255, 255, 0.72);
  outline-offset: 1px;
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
  width: 118px;
  height: 158px;
  overflow: hidden;
  border-radius: 8px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.video-cover {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  background:
    radial-gradient(circle at 28% 22%, rgba(255, 255, 255, 0.32), transparent 34%),
    linear-gradient(150deg, #cfd5dc 0%, #a8b1bb 48%, #7f8995 100%);
  color: rgba(255, 255, 255, 0.94);
}

.video-play {
  filter: drop-shadow(0 2px 8px rgba(0, 0, 0, 0.28));
}

.video-overlay {
  position: absolute;
  right: 0;
  bottom: 0;
  left: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 20px 6px 6px;
  color: #fff;
  text-align: left;
  background: linear-gradient(to top, rgba(0, 0, 0, 0.62), transparent);
}

.video-overlay strong {
  overflow: hidden;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.3;
  text-overflow: ellipsis;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.35);
  white-space: nowrap;
}

.video-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
  overflow: hidden;
}

.video-tags em {
  max-width: 100%;
  overflow: hidden;
  padding: 0 4px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.18);
  font-size: 9px;
  font-style: normal;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.warning-placeholder {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 240px;
  padding: 9px 11px;
  border: 1px dashed #f59e0b;
  border-radius: 8px;
  background: #fffbeb;
  color: #b45309;
  cursor: pointer;
  text-align: left;
}

.warning-placeholder:hover {
  background: #fef3c7;
}

.warning-placeholder-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.warning-placeholder-text strong {
  overflow: hidden;
  font-size: 12px;
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.warning-placeholder-text small {
  color: #d97706;
  font-size: 11px;
  line-height: 1.3;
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
