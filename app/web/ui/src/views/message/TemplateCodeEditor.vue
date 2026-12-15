<template>
  <div class="template-code-editor">
    <pre ref="highlightRef" class="template-code-highlight" aria-hidden="true"><code v-html="highlighted"></code></pre>
    <textarea
      ref="inputRef"
      class="template-code-input"
      :value="modelValue"
      spellcheck="false"
      wrap="off"
      :placeholder="placeholder"
      @input="onInput"
      @scroll="syncScroll"
    />
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  placeholder: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'input'])

const highlightRef = ref(null)
const inputRef = ref(null)

const KEYWORDS = new Set([
  'if', 'elif', 'else', 'endif', 'for', 'endfor', 'in', 'set', 'endset',
  'with', 'endwith', 'block', 'endblock', 'extends', 'include', 'import',
  'from', 'as', 'macro', 'endmacro', 'call', 'endcall', 'filter', 'endfilter',
  'and', 'or', 'not', 'is', 'true', 'false', 'True', 'False', 'None',
])

const TOKEN_PATTERN = /("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(\d+(?:\.\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(\s+)|([\s\S])/g
const TAG_PATTERN = /\{#[\s\S]*?(?:#\}|$)|\{\{[\s\S]*?(?:\}\}|$)|\{%[\s\S]*?(?:%\}|$)/g

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

function highlightTag(inner, open, close) {
  let result = `<span class="tok-delimiter">${escapeHtml(open)}</span>`
  let expectFilter = false
  let match
  TOKEN_PATTERN.lastIndex = 0
  while ((match = TOKEN_PATTERN.exec(inner)) !== null) {
    const [token, stringToken, numberToken, identifier] = match
    if (stringToken !== undefined) {
      result += `<span class="tok-string">${escapeHtml(token)}</span>`
      expectFilter = false
    } else if (numberToken !== undefined) {
      result += `<span class="tok-number">${escapeHtml(token)}</span>`
      expectFilter = false
    } else if (identifier !== undefined) {
      if (expectFilter) {
        result += `<span class="tok-filter">${escapeHtml(token)}</span>`
        expectFilter = false
      } else if (KEYWORDS.has(identifier)) {
        result += `<span class="tok-keyword">${escapeHtml(token)}</span>`
      } else {
        const rest = inner.slice(TOKEN_PATTERN.lastIndex)
        const isCall = /^\s*\(/.test(rest)
        const className = isCall ? 'tok-function' : 'tok-variable'
        result += `<span class="${className}">${escapeHtml(token)}</span>`
      }
    } else if (/^\s+$/.test(token)) {
      result += escapeHtml(token)
    } else {
      if (token === '|') expectFilter = true
      else expectFilter = false
      result += `<span class="tok-operator">${escapeHtml(token)}</span>`
    }
  }
  if (close) result += `<span class="tok-delimiter">${escapeHtml(close)}</span>`
  return result
}

function highlightTemplate(source) {
  const text = String(source || '')
  if (!text) return ''
  let result = ''
  let lastIndex = 0
  let match
  TAG_PATTERN.lastIndex = 0
  while ((match = TAG_PATTERN.exec(text)) !== null) {
    if (match.index > lastIndex) result += escapeHtml(text.slice(lastIndex, match.index))
    const tag = match[0]
    if (tag.startsWith('{#')) {
      result += `<span class="tok-comment">${escapeHtml(tag)}</span>`
    } else {
      const open = tag.slice(0, 2)
      const closeMap = { '{{': '}}', '{%': '%}' }
      const close = closeMap[open]
      const closed = tag.endsWith(close)
      const inner = closed ? tag.slice(2, -2) : tag.slice(2)
      result += highlightTag(inner, open, closed ? close : '')
    }
    lastIndex = match.index + tag.length
  }
  if (lastIndex < text.length) result += escapeHtml(text.slice(lastIndex))
  return result
}

const highlighted = computed(() => highlightTemplate(props.modelValue))

function onInput(event) {
  const value = event.target.value
  emit('update:modelValue', value)
  emit('input', event)
}

function syncScroll() {
  const input = inputRef.value
  const layer = highlightRef.value
  if (!input || !layer) return
  layer.scrollTop = input.scrollTop
  layer.scrollLeft = input.scrollLeft
}
</script>

<style scoped>
.template-code-editor {
  position: relative;
  flex: 1;
  min-height: 0;
  width: 100%;
  overflow: hidden;
  background: var(--vg-bg);
}

.template-code-highlight,
.template-code-input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  padding: 12px;
  border: none;
  box-sizing: border-box;
  font-family: var(--vg-mono);
  font-size: 12.5px;
  line-height: 1.7;
  tab-size: 4;
  white-space: pre;
}

.template-code-highlight {
  overflow: hidden;
  background: var(--vg-bg);
  color: var(--vg-fg-2);
  pointer-events: none;
}

.template-code-highlight code {
  font: inherit;
}

.template-code-input {
  z-index: 1;
  resize: none;
  outline: none;
  overflow: auto;
  background: transparent;
  color: transparent;
  caret-color: var(--vg-fg);
}

.template-code-input::placeholder {
  color: var(--vg-fg-4);
  opacity: 1;
}

.template-code-input::selection {
  background: rgba(0, 114, 245, 0.2);
}

.template-code-highlight :deep(.tok-delimiter) {
  color: #c026d3;
  font-weight: 600;
}

.template-code-highlight :deep(.tok-keyword) {
  color: #7c3aed;
  font-weight: 600;
}

.template-code-highlight :deep(.tok-function) {
  color: #2563eb;
}

.template-code-highlight :deep(.tok-string) {
  color: #15803d;
}

.template-code-highlight :deep(.tok-number) {
  color: #b45309;
}

.template-code-highlight :deep(.tok-comment) {
  color: #9ca3af;
  font-style: italic;
}

.template-code-highlight :deep(.tok-filter) {
  color: #0f766e;
}

.template-code-highlight :deep(.tok-variable) {
  color: var(--vg-fg);
}

.template-code-highlight :deep(.tok-operator) {
  color: #64748b;
}
</style>
