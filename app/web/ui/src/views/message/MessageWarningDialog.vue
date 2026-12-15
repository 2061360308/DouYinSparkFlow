<template>
  <el-dialog
    :model-value="modelValue"
    title="预览警告"
    width="720px"
    align-center
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="warning-dialog-body">
      <aside class="warning-sidebar">
        <button
          v-for="(item, index) in warnings"
          :key="item.id || index"
          type="button"
          class="warning-nav-item"
          :class="{ active: item.id === localSelectedId }"
          @click="localSelectedId = item.id"
        >
          <TriangleAlert :size="14" />
          <span class="warning-nav-text">
            <strong>{{ item.title || fallbackTitle(item, index) }}</strong>
            <small>{{ item.message || '消息渲染失败' }}</small>
          </span>
        </button>
      </aside>
      <section class="warning-detail">
        <template v-if="selectedWarning">
          <div class="warning-detail-head">
            <TriangleAlert :size="15" />
            <strong>{{ selectedWarning.title || '警告详情' }}</strong>
          </div>
          <pre class="warning-detail-content">{{ selectedWarning.detail || selectedWarning.message || '无详细信息' }}</pre>
        </template>
        <div v-else class="warning-detail-empty">暂无警告</div>
      </section>
    </div>
    <template #footer>
      <button type="button" class="warning-close-btn" @click="emit('update:modelValue', false)">关闭</button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { TriangleAlert } from '@lucide/vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  warnings: { type: Array, default: () => [] },
  selectedId: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue'])

const localSelectedId = ref('')

const selectedWarning = computed(
  () => props.warnings.find((item) => item.id === localSelectedId.value) || props.warnings[0] || null,
)

function fallbackTitle(item, index) {
  if (Number.isInteger(item.block_index)) return `第 ${item.block_index + 1} 条消息`
  return `第 ${index + 1} 条提示`
}

function syncSelection() {
  if (!props.modelValue) return
  const exists = props.warnings.some((item) => item.id === props.selectedId)
  localSelectedId.value = exists ? props.selectedId : (props.warnings[0]?.id || '')
}

watch(() => [props.modelValue, props.selectedId, props.warnings], syncSelection, {
  immediate: true,
  deep: true,
})
</script>

<style scoped>
.warning-dialog-body {
  display: flex;
  height: 360px;
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--vg-border-soft, #e5e7eb);
  border-radius: 10px;
  background: var(--vg-bg, #fff);
}

.warning-sidebar {
  display: flex;
  flex: 0 0 245px;
  flex-direction: column;
  gap: 4px;
  padding: 8px;
  overflow-y: auto;
  border-right: 1px solid var(--vg-border-soft, #e5e7eb);
  background: #fafafa;
}

.warning-nav-item {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  width: 100%;
  padding: 8px 9px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--vg-fg-2, #374151);
  text-align: left;
  cursor: pointer;
}

.warning-nav-item:hover {
  background: #f1f5f9;
}

.warning-nav-item.active {
  background: #fff7ed;
  color: #b45309;
  box-shadow: inset 2px 0 0 #f59e0b;
}

.warning-nav-item > svg {
  flex: 0 0 auto;
  margin-top: 2px;
}

.warning-nav-text {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.warning-nav-text strong {
  font-size: 12px;
  line-height: 1.3;
}

.warning-nav-text small {
  overflow: hidden;
  color: var(--vg-fg-3, #6b7280);
  font-size: 11px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.warning-detail {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 14px 16px;
  overflow: hidden;
}

.warning-detail-head {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #b45309;
  font-size: 13px;
}

.warning-detail-content {
  flex: 1;
  min-height: 0;
  margin: 0;
  padding: 10px 12px;
  overflow: auto;
  border-radius: 7px;
  background: #f8fafc;
  color: #334155;
  font-family: var(--vg-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace);
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}

.warning-detail-empty {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  color: var(--vg-fg-4, #9ca3af);
  font-size: 12px;
}

.warning-close-btn {
  padding: 7px 15px;
  border: none;
  border-radius: 5px;
  background: #f2f3f5;
  color: #606266;
  font-size: 13px;
  cursor: pointer;
}

.warning-close-btn:hover {
  background: #e5e7eb;
}
</style>
