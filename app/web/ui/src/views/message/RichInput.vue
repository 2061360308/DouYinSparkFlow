<template>
  <div
    ref="editor"
    class="rich-input"
    contenteditable="true"
    role="textbox"
    :data-placeholder="placeholder"
    @input="$emit('change')"
    @click="onClick"
    @keydown="onKeydown"
    @paste="onPaste"
  />
</template>

<script setup>
import { ref } from 'vue'

defineProps({
  placeholder: { type: String, default: '发送消息' },
})
const emit = defineEmits(['change', 'send', 'edit-function'])
const editor = ref(null)

function focus() {
  editor.value?.focus()
}

function clear() {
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

function metaText(expr, label) {
  return `${label}：{{ ${expr} }}（点击编辑）`
}

function makeFunction(expr, label, meta = null) {
  const chip = document.createElement('span')
  chip.className = 'fn-chip'
  chip.contentEditable = 'false'
  chip.dataset.expr = expr
  chip.dataset.meta = JSON.stringify(meta || {})
  chip.textContent = label
  chip.title = metaText(expr, label)
  return chip
}

function insertNode(node) {
  const root = editor.value
  if (!root) return
  root.focus()
  const selection = window.getSelection()
  let range = null
  if (selection && selection.rangeCount) {
    const current = selection.getRangeAt(0)
    if (root.contains(current.commonAncestorContainer)) range = current
  }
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
  emit('change')
}

function insertEmoji(item) {
  insertNode(makeEmoji(item))
}

function insertFunction(expr, label, meta = null) {
  insertNode(makeFunction(expr, label, meta))
}

function replaceFunction(element, expr, label, meta = null) {
  if (!element || !editor.value?.contains(element)) {
    insertFunction(expr, label, meta)
    return
  }
  element.dataset.expr = expr
  element.dataset.meta = JSON.stringify(meta || {})
  element.textContent = label
  element.title = metaText(expr, label)
  emit('change')
}

function onClick(event) {
  const chip = event.target?.closest?.('.fn-chip')
  if (!chip || !editor.value?.contains(chip)) return
  event.preventDefault()
  let meta = {}
  try {
    meta = JSON.parse(chip.dataset.meta || '{}')
  } catch (e) {
    meta = {}
  }
  emit('edit-function', {
    element: chip,
    expr: String(chip.dataset.expr || ''),
    label: String(chip.textContent || ''),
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
    if (merged.length && merged[merged.length - 1].type === segment.type) {
      merged[merged.length - 1].value += segment.value
    } else {
      merged.push({ ...segment })
    }
  }
  return merged
    .map((segment) => ({ ...segment, value: segment.value.replace(/\u200b/g, '') }))
    .filter((segment) => segment.type === 'expr' || segment.value.trim())
}

function isEmpty() {
  return getSegments().length === 0
}

function onKeydown(event) {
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

defineExpose({ focus, clear, insertEmoji, insertFunction, replaceFunction, insertText, getSegments, isEmpty })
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
  padding: 1px 6px;
  border-radius: 4px;
  background: #eef2ff;
  color: #3730a3;
  font-size: 12px;
  line-height: 18px;
  user-select: none;
}
</style>
