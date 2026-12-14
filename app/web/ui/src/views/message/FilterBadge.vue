<template>
  <el-popover
    v-model:visible="visible"
    placement="top-end"
    trigger="click"
    :width="260"
    popper-class="filter-popover"
  >
    <template #reference>
      <button
        type="button"
        class="filter-badge"
        title="筛选条件"
        @mouseenter="visible = true"
      >
        <Filter :size="12" />
      </button>
    </template>
    <div class="filter-detail">
      <div class="filter-title">筛选条件</div>
      <p>{{ summary || expression || '仅对部分好友发送' }}</p>
      <code v-if="expression && expression !== summary">{{ expression }}</code>
    </div>
  </el-popover>
</template>

<script setup>
import { ref } from 'vue'
import { Filter } from '@lucide/vue'

defineProps({
  summary: { type: String, default: '' },
  expression: { type: String, default: '' },
})
const visible = ref(false)
</script>

<style scoped>
.filter-badge {
  position: absolute;
  right: 5px;
  bottom: 4px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.2);
  color: #fff;
  cursor: pointer;
}

.filter-detail {
  font-size: 12px;
  line-height: 1.6;
  color: #303133;
}

.filter-title {
  margin-bottom: 4px;
  font-weight: 600;
}

.filter-detail p {
  margin: 0;
}

.filter-detail code {
  display: block;
  margin-top: 6px;
  padding: 5px 6px;
  border-radius: 4px;
  background: #f4f4f5;
  color: #606266;
  font-size: 11px;
  word-break: break-all;
}
</style>
