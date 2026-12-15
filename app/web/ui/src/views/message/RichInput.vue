<template>
  <div
    ref="editor"
    class="rich-input"
    contenteditable="true"
    role="textbox"
    :data-placeholder="placeholder"
    @input="onInput"
    @blur="rememberSelection"
    @mouseover="showInfo"
    @mouseout="hideInfo"
    @focusin="showInfo"
    @focusout="hideInfo"
    @scroll="hovered = null"
    @click="onClick"
    @keydown="onKeydown"
    @paste="onPaste"
  />
  <el-tooltip
    v-if="hovered"
    virtual-triggering
    :virtual-ref="hovered"
    :visible="true"
    :enterable="false"
    placement="top"
  >
    <template #content>
      <div class="fn-info">
        {{ hovered.dataset.label }} · 点击编辑<br />
        {{ hovered.dataset.expr }}
      </div>
    </template>
  </el-tooltip>
</template>

<script setup>
import { ref, shallowRef } from 'vue'

const props = defineProps({
  placeholder: { type: String, default: '发送消息' },
  emojiMap: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['change', 'send', 'edit-function'])
const editor = ref(null)
const hovered = shallowRef(null)
let savedRange = null

// 选择器和弹窗会抢走焦点，保留打开前的插入位置。
function rememberSelection() {
  const selection = window.getSelection()
  if (!selection?.rangeCount) return
  const range = selection.getRangeAt(0)
  if (editor.value?.contains(range.commonAncestorContainer)) savedRange = range.cloneRange()
}

function showInfo(event) {
  hovered.value = event.target.closest('.fn-chip')
}

function hideInfo(event) {
  if (!hovered.value?.contains(event.relatedTarget)) hovered.value = null
}

function onInput() {
  hovered.value = null
  emit('change')
}

function focus() {
  editor.value?.focus()
}

function clear() {
  savedRange = null
  hovered.value = null
  if (editor.value) editor.value.innerHTML = ''
  emit('change')
}

function makeEmoji(item) {
  const img = document.createElement('img')
  img.className = 'inline-emoji'
  img.src = item.url
  img.alt = `[${item.name}]`
  img.title = item.name
  img.draggable = false
  img.dataset.name = item.name
  return img
}

function makeFunction(expr, label, meta = null) {
  const chip = document.createElement('span')
  chip.className = 'fn-chip el-tag el-tag--primary el-tag--light el-tag--small'
  chip.tabIndex = 0
  chip.setAttribute('role', 'button')
  chip.setAttribute('aria-label', label)
  chip.contentEditable = 'false'
  chip.dataset.expr = expr
  chip.dataset.meta = JSON.stringify(meta || {})
  chip.dataset.label = label
  chip.textContent = label
  const close = document.createElement('button')
  close.type = 'button'
  close.className = 'fn-close'
  close.setAttribute('aria-label', '删除' + label)
  close.textContent = '×'
  chip.append(close)
  return chip
}

function insertNode(node) {
  const root = editor.value
  if (!root) return
  if (document.activeElement === root) rememberSelection()
  let range = savedRange && root.contains(savedRange.commonAncestorContainer) ? savedRange : null
  root.focus()
  const selection = window.getSelection()
  if (!range) {
    range = document.createRange()
    range.selectNodeContents(root)
    range.collapse(false)
  }
  range.deleteContents()
  range.insertNode(node)
  const space = document.createTextNode('\u200b')
  node.after(space)
  range.setStartAfter(space)
  range.setEndAfter(space)
  selection?.removeAllRanges()
  selection?.addRange(range)
  savedRange = range.cloneRange()
  emit('change')
}

function insertEmoji(item) {
  insertNode(makeEmoji(item))
}

function appendText(root, text) {
  const pattern = /\[([^\]]+)\]/g
  let cursor = 0
  let match
  while ((match = pattern.exec(text))) {
    if (match.index > cursor) root.append(document.createTextNode(text.slice(cursor, match.index)))
    const item = props.emojiMap[match[1]]
    root.append(item ? makeEmoji(item) : document.createTextNode(match[0]))
    cursor = match.index + match[0].length
  }
  if (cursor < text.length) root.append(document.createTextNode(text.slice(cursor)))
}

function setSegments(segments) {
  savedRange = null
  hovered.value = null
  const root = editor.value
  if (!root) return
  root.innerHTML = ''
  for (const segment of segments || []) {
    if (segment.type === 'expr') {
      const expr = String(segment.value || '').trim()
      if (expr) root.append(makeFunction(expr, segment.label || expr, segment.meta || { type: 'raw' }))
    } else if (segment.value) {
      appendText(root, String(segment.value))
    }
  }
  emit('change')
}

function insertFunction(expr, label, meta = null) {
  insertNode(makeFunction(expr, label, meta))
}

function replaceFunction(element, expr, label, meta = null) {
  if (!element || !editor.value?.contains(element)) {
    insertFunction(expr, label, meta)
    return
  }
  hovered.value = null
  const chip = makeFunction(expr, label, meta)
  element.replaceWith(chip)
  savedRange = document.createRange()
  savedRange.setStartAfter(chip)
  savedRange.collapse(true)
  emit('change')
}

function onClick(event) {
  const chip = event.target?.closest?.('.fn-chip')
  if (!chip || !editor.value?.contains(chip)) return
  event.preventDefault()
  hovered.value = null
  if (event.target.closest('.fn-close')) {
    const next = chip.nextSibling
    chip.remove()
    if (next?.nodeType === Node.TEXT_NODE && next.data.startsWith('\u200b')) {
      next.deleteData(0, 1)
      if (!next.length) next.remove()
    }
    emit('change')
    return
  }
  let meta = {}
  try {
    meta = JSON.parse(chip.dataset.meta || '{}')
  } catch (e) {
    meta = {}
  }
  emit('edit-function', {
    element: chip,
    expr: String(chip.dataset.expr || ''),
    label: chip.dataset.label,
    meta,
  })
}

function insertText(text) {
  insertNode(document.createTextNode(String(text || '')))
}

function isBlock(element) {
  return element && /^(DIV|P)$/.test(element.tagName || '')
}

function collect(node, segments) {
  if (node.nodeType === Node.TEXT_NODE) {
    const text = String(node.textContent || '').replace(/\u200b/g, '').replace(/\u00a0/g, ' ')
    if (text) segments.push({ type: 'text', value: text })
    return
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return
  const element = node
  if (element.tagName === 'IMG' && element.dataset.name) {
    segments.push({ type: 'text', value: `[${element.dataset.name}]` })
    return
  }
  if (element.classList?.contains('fn-chip')) {
    const expr = String(element.dataset.expr || '').trim()
    if (expr) segments.push({ type: 'expr', value: expr })
    return
  }
  if (element.tagName === 'BR') {
    segments.push({ type: 'text', value: '\n' })
    return
  }
  const block = isBlock(element)
  if (block) segments.push({ type: 'text', value: '\n' })
  element.childNodes.forEach((child) => collect(child, segments))
  if (block) segments.push({ type: 'text', value: '\n' })
}

function getSegments() {
  const segments = []
  editor.value?.childNodes.forEach((node) => collect(node, segments))
  const merged = []
  for (const segment of segments) {
    if (!segment.value) continue
    if (segment.type === 'text' && merged.at(-1)?.type === 'text') {
      merged[merged.length - 1].value += segment.value
    } else {
      merged.push({ ...segment })
    }
  }
  return merged.some(segment => segment.value.trim()) ? merged : []
}

function isEmpty() {
  return getSegments().length === 0
}

function onKeydown(event) {
  if (event.target.closest('.fn-chip')) {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      event.target.click()
    }
    return
  }
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    emit('send')
  }
}

function onPaste(event) {
  event.preventDefault()
  const text = event.clipboardData?.getData('text/plain') || ''
  if (text) insertText(text)
}

defineExpose({ focus, clear, insertEmoji, insertFunction, replaceFunction, insertText, setSegments, getSegments, isEmpty })
</script>

<style scoped>
.rich-input {
  min-height: 24px;
  max-height: 120px;
  overflow-y: auto;
  outline: none;
  font-size: 13px;
  line-height: 1.65;
  color: var(--vg-fg);
  white-space: pre-wrap;
  word-break: break-word;
}

.rich-input:empty::before {
  content: attr(data-placeholder);
  color: var(--vg-fg-4);
  pointer-events: none;
}

.rich-input :deep(.inline-emoji) {
  display: inline-block;
  width: 22px;
  height: 22px;
  margin: 0 1px;
  vertical-align: -5px;
  object-fit: contain;
}

.rich-input :deep(.fn-chip) {
  display: inline-flex;
  align-items: center;
  margin: 0 2px;
  padding: 0 4px 0 7px;
  cursor: pointer;
  user-select: none;
  vertical-align: middle;
}

.rich-input :deep(.fn-close) {
  visibility: hidden;
  width: 14px;
  height: 14px;
  padding: 0;
  margin-left: 3px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: inherit;
  font: 14px/14px sans-serif;
  cursor: pointer;
}

.rich-input :deep(.fn-chip:is(:hover, :focus-within) .fn-close) {
  visibility: visible;
}

.rich-input :deep(.fn-close:hover) {
  color: white;
  background: var(--el-color-primary);
}

.fn-info {
  max-width: min(320px, 75vw);
  overflow-wrap: anywhere;
}
</style>
