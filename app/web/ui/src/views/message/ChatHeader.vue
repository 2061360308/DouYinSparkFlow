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
      <el-radio-group class="mode-switch" :model-value="mode" @change="$emit('mode-change', $event)">
        <el-radio-button value="standard">简易模式</el-radio-button>
        <el-radio-button value="advanced">高级模式</el-radio-button>
      </el-radio-group>
    </div>
  </div>
</template>

<script setup>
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
  padding: 3px;
  border-radius: 999px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.mode-switch :deep(.el-radio-button__inner) {
  padding: 5px 13px;
  border: none;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--vg-fg-3);
  font-size: 12px;
}

.mode-switch :deep(.el-radio-button:first-child .el-radio-button__inner) {
  border-radius: 999px 0 0 999px;
}

.mode-switch :deep(.el-radio-button:last-child .el-radio-button__inner) {
  border-radius: 0 999px 999px 0;
}

.mode-switch :deep(.el-radio-button__original-radio:checked + .el-radio-button__inner) {
  background: var(--vg-fg);
  color: #fff;
  box-shadow: none;
}
</style>
