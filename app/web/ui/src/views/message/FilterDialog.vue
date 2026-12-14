<template>
  <el-dialog
    :model-value="modelValue"
    title="设置筛选条件"
    width="560px"
    destroy-on-close
    @update:model-value="$emit('update:modelValue', $event)"
    @open="reset"
  >
    <div class="filter-dialog">
      <div class="filter-row mode-row">
        <span class="row-label">组合方式</span>
        <el-radio-group v-model="mode">
          <el-radio value="all">满足全部</el-radio>
          <el-radio value="any">满足任一</el-radio>
        </el-radio-group>
      </div>

      <div v-for="(row, index) in rows" :key="index" class="condition-row">
        <el-select v-model="row.field" class="field-select" @change="onFieldChange(row)">
          <el-option v-for="item in fieldOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>

        <el-select v-model="row.op" class="op-select">
          <el-option v-for="item in opOptions(row.field)" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>

        <el-checkbox-group v-if="row.field === 'weekday'" v-model="row.values" class="weekday-group">
          <el-checkbox v-for="day in weekdays" :key="day" :value="day">{{ day }}</el-checkbox>
        </el-checkbox-group>

        <el-select
          v-else-if="isAccountField(row.field)"
          v-model="row.values"
          class="value-select"
          multiple
          filterable
          placeholder="选择账号"
        >
          <el-option
            v-for="item in accountOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>

        <el-select
          v-else-if="isFriendField(row.field)"
          v-model="row.values"
          class="value-select"
          multiple
          filterable
          allow-create
          default-first-option
          placeholder="选择或输入好友"
        >
          <el-option v-for="name in friendOptions" :key="name" :label="name" :value="name" />
        </el-select>

        <el-input
          v-else
          :model-value="row.values.join('，')"
          class="value-input"
          :placeholder="valuePlaceholder(row.field)"
          @update:model-value="setValues(row, $event)"
        />

        <button type="button" class="remove-row" title="删除条件" @click="rows.splice(index, 1)">
          <Trash2 :size="14" />
        </button>
      </div>

      <button type="button" class="add-condition" @click="addRow">
        <Plus :size="14" /> 添加条件
      </button>

      <p class="hint">
        账号条件按任务账号匹配；好友条件按昵称/备注匹配；日期使用 YYYY-MM-DD，星期使用「星期一」等中文。
      </p>
    </div>

    <template #footer>
      <button class="dialog-btn secondary" @click="$emit('update:modelValue', false)">取消</button>
      <button class="dialog-btn primary" @click="save">确定</button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Plus, Trash2 } from '@lucide/vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  conditions: { type: Array, default: () => [] },
  conditionMode: { type: String, default: 'all' },
  friendOptions: { type: Array, default: () => [] },
  accountOptions: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'save'])

const fieldOptions = [
  { value: 'friend', label: '好友昵称' },
  { value: 'remark', label: '好友备注' },
  { value: 'nickname', label: '好友抖音昵称' },
  { value: 'douyin_id', label: '好友抖音号' },
  { value: 'uid', label: '好友 uid' },
  { value: 'account_unique_id', label: '账号' },
  { value: 'weekday', label: '星期' },
  { value: 'date', label: '日期' },
  { value: 'hour', label: '小时' },
]
const weekdays = ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日']
const rows = ref([])
const mode = ref('all')

const friendFields = new Set(['friend', 'remark', 'nickname', 'douyin_id', 'uid'])

function isFriendField(field) {
  return friendFields.has(field)
}

function isAccountField(field) {
  return field === 'account_unique_id'
}

function defaultRow() {
  return { field: 'friend', op: 'in', values: [] }
}

function addRow() {
  rows.value.push(defaultRow())
}

function reset() {
  rows.value = (props.conditions || []).map((item) => ({
    field: item.field || 'friend',
    op: item.op || 'in',
    values: Array.isArray(item.values) ? [...item.values] : [],
  }))
  if (!rows.value.length) rows.value.push(defaultRow())
  mode.value = props.conditionMode === 'any' ? 'any' : 'all'
}

function onFieldChange(row) {
  row.values = []
  row.op = row.field === 'weekday' || row.field === 'date' ? 'in' : 'in'
}

function opOptions(field) {
  if (field === 'account_unique_id') {
    return [
      { value: 'in', label: '在所选账号' },
      { value: 'not_in', label: '不在所选账号' },
    ]
  }
  if (field === 'weekday') {
    return [
      { value: 'in', label: '在所选星期' },
      { value: 'not_in', label: '不在所选星期' },
    ]
  }
  if (field === 'date' || field === 'hour') {
    return [
      { value: 'eq', label: '等于' },
      { value: 'ne', label: '不等于' },
      { value: 'in', label: '在列表中' },
      { value: 'not_in', label: '不在列表中' },
    ]
  }
  return [
    { value: 'in', label: '在列表中' },
    { value: 'not_in', label: '不在列表中' },
    { value: 'contains', label: '包含' },
    { value: 'not_contains', label: '不包含' },
    { value: 'eq', label: '等于' },
    { value: 'ne', label: '不等于' },
    { value: 'regex', label: '正则匹配' },
    { value: 'not_regex', label: '正则不匹配' },
  ]
}

function setValues(row, text) {
  row.values = String(text || '')
    .split(/[，,]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function valuePlaceholder(field) {
  if (field === 'date') return 'YYYY-MM-DD，多个用逗号分隔'
  if (field === 'hour') return '0-23，多个用逗号分隔'
  return '输入值，多个用逗号分隔'
}

function save() {
  const conditions = rows.value
    .map((row) => ({
      field: row.field,
      op: row.op,
      values: (row.values || []).map((item) => String(item).trim()).filter(Boolean),
    }))
    .filter((item) => item.values.length)
  if ((rows.value.length && !conditions.length) || conditions.length !== rows.value.length) {
    ElMessage({ type: 'warning', message: '请填写完整的筛选条件' })
    return
  }
  emit('save', { conditions, condition_mode: mode.value })
  emit('update:modelValue', false)
}
</script>

<style scoped>
.filter-dialog {
  display: flex;
  max-height: min(62vh, 560px);
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
  padding-right: 4px;
}

.filter-row,
.condition-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.row-label {
  flex: 0 0 64px;
  font-size: 12px;
  color: #606266;
}

.field-select {
  width: 118px;
  flex: 0 0 118px;
}

.op-select {
  width: 108px;
  flex: 0 0 108px;
}

.value-select,
.value-input {
  flex: 1;
  min-width: 0;
}

.weekday-group {
  display: flex;
  flex-wrap: wrap;
  flex: 1;
  gap: 2px 8px;
}

.remove-row {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: #909399;
  cursor: pointer;
}

.remove-row:hover {
  background: #f2f3f5;
  color: #f56c6c;
}

.add-condition {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  align-self: flex-start;
  padding: 5px 8px;
  border: 1px dashed #c0c4cc;
  border-radius: 5px;
  background: transparent;
  color: #606266;
  font-size: 12px;
  cursor: pointer;
}

.hint {
  margin: 0;
  color: #909399;
  font-size: 11.5px;
  line-height: 1.6;
}

.dialog-btn {
  padding: 7px 15px;
  border: none;
  border-radius: 5px;
  font-size: 13px;
  cursor: pointer;
}

.dialog-btn.secondary {
  background: #f2f3f5;
  color: #606266;
}

.dialog-btn.primary {
  margin-left: 8px;
  background: #171717;
  color: #fff;
}
</style>
