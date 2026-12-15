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
        v-if="warningCount > 0"
        type="button"
        class="refresh-btn warning-btn"
        :title="`查看 ${warningCount} 条预览警告`"
        @click="$emit('open-warnings')"
      >
        <TriangleAlert :size="14" />
        <span>{{ warningCount }}</span>
      </button>
      <button
        type="button"
        class="refresh-btn head-icon-btn test-send-btn"
        title="测试发送"
        aria-label="测试发送"
        @click="$emit('test-send')"
      >
        <svg class="head-icon" viewBox="0 0 1024 1024" aria-hidden="true">
          <path d="M797.952 145.408c56.277333-30.933333 122.794667 18.858667 108.885333 81.578667L781.226667 794.410667a74.666667 74.666667 0 0 1-100.437334 53.248l-287.189333-113.92 23.552-59.477334 287.232 113.92a10.666667 10.666667 0 0 0 14.336-7.637333L844.373333 213.162667a10.666667 10.666667 0 0 0-15.573333-11.690667l-643.669333 354.133333a10.666667 10.666667 0 0 0 1.706666 19.456l70.613334 24.277334a32 32 0 0 1-20.778667 60.544l-70.656-24.32c-61.269333-21.034667-68.48-104.789333-11.733333-136.021334l643.669333-354.133333z" fill="currentColor" />
          <path d="M830.208 169.898667l46.250667 44.202666-457.514667 478.293334a10.666667 10.666667 0 0 0-2.944 7.381333v118.954667l73.386667-73.386667 45.226666 45.269333-128 128A32 32 0 0 1 352 896v-196.224c0-19.2 7.424-37.717333 20.693333-51.626667l457.514667-478.293333z" fill="currentColor" />
        </svg>
      </button>
      <button
        type="button"
        class="refresh-btn head-icon-btn"
        :disabled="!hasFunctions"
        :title="functionsExpanded ? '折叠函数' : '展开函数'"
        :aria-label="functionsExpanded ? '折叠函数' : '展开函数'"
        @click="$emit('toggle-functions')"
      >
        <svg v-if="functionsExpanded" class="head-icon" viewBox="0 0 1024 1024" aria-hidden="true">
          <path d="M602.174439 477.021659c-11.239024 0-22.540488-4.295805-31.144585-12.899903-17.195707-17.195707-17.195707-45.093463 0-62.289171l252.903024-252.965463c17.195707-17.195707 45.093463-17.195707 62.289171 0s17.195707 45.093463 0 62.289171L633.319024 464.121756a44.007024 44.007024 0 0 1-31.144585 12.899903z" fill="currentColor" />
          <path d="M797.208976 488.010927H602.174439c-24.326244 0-44.044488-19.718244-44.044488-44.044488V248.807024c0-24.326244 19.718244-44.044488 44.044488-44.044487s44.044488 19.718244 44.044488 44.044487v151.114927h150.990049c24.326244 0 44.044488 19.718244 44.044487 44.044488 0 24.326244-19.718244 44.044488-44.044487 44.044488zM168.922537 894.114341c-11.239024 0-22.540488-4.295805-31.144586-12.899902-17.195707-17.195707-17.195707-45.093463 0-62.289171L390.743415 565.959805c17.195707-17.195707 45.093463-17.195707 62.28917 0 17.195707 17.195707 17.195707 45.093463 0 62.289171L200.067122 881.214439a43.984546 43.984546 0 0 1-31.144585 12.899902z" fill="currentColor" />
          <path d="M421.888 829.065366c-24.326244 0-44.044488-19.718244-44.044488-44.044488V633.905951H226.791024c-24.326244 0-44.044488-19.718244-44.044487-44.044488 0-24.326244 19.718244-44.044488 44.044487-44.044487h195.096976c24.326244 0 44.044488 19.718244 44.044488 44.044487v195.159415c0 24.313756-19.718244 44.044488-44.044488 44.044488zM168.922537 406.065951c-24.326244 0-44.044488-19.718244-44.044488-44.044488V170.558439c0-24.326244 19.718244-44.044488 44.044488-44.044488h191.900097c24.326244 0 44.044488 19.718244 44.044488 44.044488s-19.718244 44.044488-44.044488 44.044488h-147.85561V362.021463c0 24.326244-19.718244 44.044488-44.044487 44.044488zM855.077463 897.486049H659.668293c-24.326244 0-44.044488-19.718244-44.044488-44.044488s19.718244-44.044488 44.044488-44.044488h151.352195V661.978537c0-24.326244 19.718244-44.044488 44.044488-44.044488S899.121951 637.652293 899.121951 661.978537v191.475512c0 24.313756-19.718244 44.032-44.044488 44.032z" fill="currentColor" />
        </svg>
        <svg v-else class="head-icon" viewBox="0 0 1024 1024" aria-hidden="true">
          <path d="M612.027317 477.021659c-11.239024 0-22.540488-4.295805-31.144585-12.899903-17.195707-17.195707-17.195707-45.093463 0-62.289171l252.965463-252.965463c17.195707-17.195707 45.093463-17.195707 62.289171 0s17.195707 45.093463 0 62.289171L643.171902 464.121756a44.007024 44.007024 0 0 1-31.144585 12.899903z" fill="currentColor" />
          <path d="M864.980293 419.21561c-24.326244 0-44.044488-19.718244-44.044488-44.044488V224.056195H669.883317c-24.326244 0-44.044488-19.718244-44.044488-44.044488s19.718244-44.044488 44.044488-44.044487h195.096976c24.326244 0 44.044488 19.718244 44.044487 44.044487v195.159415c0 24.326244-19.718244 44.044488-44.044487 44.044488zM178.837854 894.114341c-11.239024 0-22.540488-4.295805-31.144586-12.899902-17.195707-17.195707-17.195707-45.093463 0-62.289171l252.903025-252.965463c17.195707-17.195707 45.093463-17.195707 62.28917 0 17.195707 17.195707 17.195707 45.093463 0 62.289171L209.982439 881.214439a44.007024 44.007024 0 0 1-31.144585 12.899902z" fill="currentColor" />
          <path d="M373.87239 897.486049H178.837854c-24.326244 0-44.044488-19.718244-44.044488-44.044488V658.357073c0-24.326244 19.718244-44.044488 44.044488-44.044488s44.044488 19.718244 44.044487 44.044488v151.052488h150.990049c24.326244 0 44.044488 19.718244 44.044488 44.044488s-19.718244 44.032-44.044488 44.032zM178.837854 406.065951c-24.326244 0-44.044488-19.718244-44.044488-44.044488V170.558439c0-24.326244 19.718244-44.044488 44.044488-44.044488h191.900097c24.326244 0 44.044488 19.718244 44.044488 44.044488s-19.718244 44.044488-44.044488 44.044488h-147.85561V362.021463c0 24.326244-19.718244 44.044488-44.044487 44.044488zM864.980293 897.486049H669.58361c-24.326244 0-44.044488-19.718244-44.044488-44.044488s19.718244-44.044488 44.044488-44.044488h151.352195V661.978537c0-24.326244 19.718244-44.044488 44.044488-44.044488s44.044488 19.718244 44.044487 44.044488v191.475512c0 24.313756-19.718244 44.032-44.044487 44.032z" fill="currentColor" />
        </svg>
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
import { ArrowLeftRight, TriangleAlert } from '@lucide/vue'

defineProps({
  accounts: { type: Array, default: () => [] },
  account: { type: String, default: '' },
  mode: { type: String, default: 'standard' },
  functionsExpanded: { type: Boolean, default: false },
  hasFunctions: { type: Boolean, default: false },
  syncing: { type: Boolean, default: false },
  warningCount: { type: Number, default: 0 },
})
defineEmits(['account-change', 'mode-change', 'toggle-functions', 'open-warnings', 'test-send'])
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

.head-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  flex: 0 0 auto;
}

.head-icon {
  display: block;
  width: 15px;
  height: 15px;
}

.test-send-btn:hover:not(:disabled) {
  color: var(--vg-fg);
}

.warning-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: #fff7ed;
  color: #b45309;
}

.warning-btn:hover:not(:disabled) {
  background: #ffedd5;
}

.mode-switch {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}
</style>
