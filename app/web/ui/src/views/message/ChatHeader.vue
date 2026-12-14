<template>
  <div class="chat-head-content">
    <el-select
      :model-value="account"
      class="account-select"
      size="small"
      placeholder="全部账号"
      @update:model-value="$emit('account-change', $event)"
    >
      <el-option label="全部账号" value="" />
      <el-option v-for="item in accounts" :key="item.value" :label="item.label" :value="item.value" />
    </el-select>

    <span v-if="syncing" class="sync-status">同步中…</span>

    <div class="head-actions">
      <button
        type="button"
        class="refresh-btn"
        :disabled="refreshing"
        @click="$emit('refresh')"
      >
        {{ refreshing ? '刷新中…' : '刷新一言' }}
      </button>
      <button
        type="button"
        class="refresh-btn mode-switch"
        :disabled="syncing"
        :title="mode === 'standard' ? '切换到高级模式' : '切换到普通模式'"
        @click="$emit('mode-change', mode === 'standard' ? 'advanced' : 'standard')"
      >
        <ArrowLeftRight :size="14" />
        {{ mode === 'standard' ? '高级模式' : '普通模式' }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { ArrowLeftRight } from '@lucide/vue'

defineProps({
  accounts: { type: Array, default: () => [] },
  account: { type: String, default: '' },
  mode: { type: String, default: 'standard' },
  refreshing: { type: Boolean, default: false },
  syncing: { type: Boolean, default: false },
})
defineEmits(['account-change', 'mode-change', 'refresh'])
</script>

<style scoped>
.chat-head-content {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  width: 100%;
}

.account-select {
  width: 170px;
}

.sync-status {
  color: var(--vg-fg-4);
  font-size: 12px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
}

.refresh-btn {
  padding: 5px 10px;
  border: none;
  border-radius: 6px;
  background: var(--vg-bg-subtle);
  color: var(--vg-fg-2);
  font-size: 12px;
  cursor: pointer;
}

.refresh-btn:hover:not(:disabled) {
  background: var(--vg-bg-hover);
}

.refresh-btn:disabled {
  opacity: 0.55;
  cursor: default;
}

.mode-switch {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}
</style>
