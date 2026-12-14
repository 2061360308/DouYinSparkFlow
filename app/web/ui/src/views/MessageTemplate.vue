<template>
  <div class="message-template-page">
    <div v-if="warnings.length" class="warning-bar">
      <span v-for="warning in warnings" :key="warning">{{ warning }}</span>
    </div>

    <div v-show="mode === 'standard'" class="standard-layout">
      <div class="standard-chat">
        <ChatPreview
          ref="chatPreview"
          :messages="previewMessages"
          :emoji-map="emojiMap"
          @message-contextmenu="openContextMenu"
        >
          <template #head>
            <ChatHeader
              :accounts="accountOptions"
              :account="selectedAccount"
              :mode="mode"
              :refreshing="refreshingHitokoto"
              :syncing="standardBusy || loading"
              @account-change="onAccountChange"
              @mode-change="onModeChange"
              @refresh="refreshHitokoto"
            />
          </template>
        </ChatPreview>

        <div class="composer">
          <div class="composer-box">
            <RichInput
              ref="richInput"
              placeholder="发送消息"
              @change="draftEmpty = richInput?.isEmpty() ?? true"
              @send="sendText"
              @edit-function="editFunction"
            />
            <div class="composer-actions">
              <el-popover
                v-model:visible="fileMenuVisible"
                placement="top-start"
                :width="150"
                trigger="click"
              >
                <template #reference>
                  <button type="button" class="tool-btn" title="文件">
                    <Folder :size="18" />
                  </button>
                </template>
                <div class="tool-menu">
                  <button type="button" @click="pickLocalImage">本地选择</button>
                  <button type="button" @click="openImageDialog">在线链接</button>
                </div>
              </el-popover>

              <el-popover
                v-model:visible="emojiVisible"
                placement="top"
                width="min(360px, calc(100vw - 24px))"
                :show-arrow="false"
                trigger="click"
                popper-class="emoji-popover"
              >
                <template #reference>
                  <button type="button" class="tool-btn" title="表情">
                    <Smile :size="18" />
                  </button>
                </template>
                <EmojiPicker
                  :catalog="emojiCatalog"
                  @select-dynamic="addSticker"
                  @select-text="insertTextEmoji"
                />
              </el-popover>

              <button type="button" class="tool-btn" title="视频" @click="openVideoDialog">
                <Video :size="18" />
              </button>

              <el-popover
                v-model:visible="moreVisible"
                placement="top"
                :width="190"
                trigger="click"
              >
                <template #reference>
                  <button type="button" class="tool-btn" title="更多">
                    <MoreHorizontal :size="18" />
                  </button>
                </template>
                <div class="tool-menu function-menu">
                  <button type="button" @click="openFunction('datetime')">日期时间</button>
                  <button type="button" @click="openFunction('hitokoto')">一言</button>
                  <button type="button" @click="openFunction('friend')">用户信息</button>
                </div>
              </el-popover>

              <button
                type="button"
                class="send-btn"
                :disabled="draftEmpty"
                title="发送"
                @click="sendText"
              >
                <ArrowUp :size="18" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="mode === 'advanced'" class="advanced-layout">
      <div class="editor-pane">
        <div class="pane-head">
          <span>Jinja2 模板</span>
          <span class="pane-hint">支持 text / image / video / sticker 与 {% if %}</span>
        </div>
        <textarea
          v-model="advancedTemplate"
          class="advanced-editor"
          spellcheck="false"
          placeholder="在这里直接编辑消息模板"
          @input="onAdvancedInput"
        />
      </div>
      <div class="preview-pane">
        <ChatPreview :messages="previewMessages" :emoji-map="emojiMap">
          <template #head>
            <ChatHeader
              :accounts="accountOptions"
              :account="selectedAccount"
              :mode="mode"
              :refreshing="refreshingHitokoto"
              :syncing="loading"
              @account-change="onAccountChange"
              @mode-change="onModeChange"
              @refresh="refreshHitokoto"
            />
          </template>
        </ChatPreview>
      </div>
    </div>

    <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/gif,image/webp" hidden @change="onFileSelected" />

    <el-dialog v-model="imageDialog.visible" title="添加在线图片" width="460px">
      <div class="dialog-form">
        <label>图片链接</label>
        <el-input v-model="imageDialog.url" placeholder="https://..." />
        <label>图片描述（可选）</label>
        <el-input v-model="imageDialog.alt" placeholder="图片描述" />
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="imageDialog.visible = false">取消</button>
        <button class="dialog-btn primary" @click="addOnlineImage">添加</button>
      </template>
    </el-dialog>

    <el-dialog v-model="videoDialog.visible" title="添加视频分享" width="480px">
      <div class="dialog-form">
        <label>视频来源</label>
        <el-select v-model="videoDialog.source" class="full">
          <el-option label="热门视频随机一条" value="hot" />
          <el-option label="我的喜欢随机一条" value="liked" />
          <el-option label="指定视频链接" value="url" />
        </el-select>
        <template v-if="videoDialog.source === 'url'">
          <label>视频链接</label>
          <el-input v-model="videoDialog.url" placeholder="https://www.douyin.com/video/..." />
        </template>
        <span v-else>发送时从{{ videoDialog.source === 'hot' ? '抖音热门视频' : '发送账号的喜欢列表' }}中随机选择一条。</span>
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="videoDialog.visible = false">取消</button>
        <button class="dialog-btn primary" @click="addVideo">添加</button>
      </template>
    </el-dialog>

    <el-dialog v-model="functionDialog.visible" :title="functionDialogTitle" width="480px">
      <div v-if="functionDialog.kind === 'hitokoto'" class="dialog-form">
        <label>一言类型</label>
        <el-checkbox-group v-model="hitokotoForm.types">
          <el-checkbox v-for="item in options.hitokoto_options || []" :key="item" :value="item">{{ item }}</el-checkbox>
        </el-checkbox-group>
        <label>超时（秒）</label>
        <el-input-number v-model="hitokotoForm.timeout" :min="1" :max="30" />
      </div>
      <div v-else-if="functionDialog.kind === 'friend'" class="dialog-form">
        <label>用户信息类型</label>
        <el-select v-model="friendForm.field" class="full">
          <el-option label="好友昵称" value="friend" />
          <el-option label="好友备注" value="remark" />
          <el-option label="好友抖音昵称" value="nickname" />
          <el-option label="好友抖音号" value="douyin_id" />
          <el-option label="好友 UID" value="uid" />
        </el-select>
      </div>
      <div v-else class="dialog-form">
        <label>插入格式</label>
        <el-select v-model="nowForm.kind" class="full">
          <el-option label="日期" value="date" />
          <el-option label="时间" value="time" />
          <el-option label="日期时间" value="datetime" />
          <el-option label="星期" value="weekday" />
          <el-option label="农历" value="lunar" />
          <el-option label="年" value="year" />
          <el-option label="月" value="month" />
          <el-option label="日" value="day" />
          <el-option label="小时" value="hour" />
          <el-option label="分钟" value="minute" />
          <el-option label="秒" value="second" />
          <el-option label="时间戳" value="timestamp" />
        </el-select>
        <template v-if="nowForm.kind === 'lunar'">
          <label>农历格式</label>
          <el-select v-model="nowForm.lunar_style" class="full">
            <el-option label="中文" value="chinese" />
            <el-option label="数字" value="numeric" />
            <el-option label="中文+数字" value="both" />
          </el-select>
        </template>
        <label>格式（可选）</label>
        <el-input v-model="nowForm.format" placeholder="如 %Y-%m-%d" />
        <label>偏移天数</label>
        <el-input-number v-model="nowForm.offset_days" :min="-3650" :max="3650" />
        <label>时区（可选）</label>
        <el-input v-model="nowForm.tz" placeholder="如 Asia/Shanghai" />
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="functionDialog.visible = false">取消</button>
        <button class="dialog-btn primary" @click="applyFunction">{{ functionDialog.editing ? '保存' : '插入' }}</button>
      </template>
    </el-dialog>

    <FilterDialog
      v-model="filterDialog.visible"
      :conditions="filterDialog.conditions"
      :condition-mode="filterDialog.mode"
      :friend-options="friendOptions"
      :account-options="accountOptions"
      @save="applyFilter"
    />

    <div
      v-if="contextMenu.visible"
      class="message-menu"
      :style="{ left: contextMenu.x + 'px', top: contextMenu.y + 'px' }"
      @click.stop
    >
      <button type="button" @click="openFilter">
        <Filter :size="18" />
        <span>筛选</span>
      </button>
      <button type="button" class="danger" @click="deleteMessage">
        <Trash2 :size="18" />
        <span>删除</span>
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ArrowUp, Filter, Folder, MoreHorizontal, Smile, Trash2, Video } from '@lucide/vue'
import { py } from '../api'
import ChatHeader from './message/ChatHeader.vue'
import ChatPreview from './message/ChatPreview.vue'
import EmojiPicker from './message/EmojiPicker.vue'
import FilterDialog from './message/FilterDialog.vue'
import RichInput from './message/RichInput.vue'

const props = defineProps({
  config: { type: Object, required: true },
  options: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['change'])

const mode = ref('standard')
const blocks = ref([])
const advancedTemplate = ref('')
const previewResult = ref({ messages: [], warnings: [], error: '' })
const selectedAccount = ref('')
const emojiCatalog = ref({ default: [], dynamic: [] })
const loading = ref(false)
const standardBusy = ref(false)
const refreshingHitokoto = ref(false)
const draftEmpty = ref(true)
const richInput = ref(null)
const chatPreview = ref(null)
const fileInput = ref(null)

const fileMenuVisible = ref(false)
const emojiVisible = ref(false)
const moreVisible = ref(false)

const imageDialog = ref({ visible: false, url: '', alt: '' })
const videoDialog = ref({ visible: false, url: '', source: 'hot' })
const functionDialog = ref({ visible: false, kind: 'datetime', editing: null })
const nowForm = ref({ kind: 'date', format: '', offset_days: 0, tz: '', lunar_style: 'chinese' })
const hitokotoForm = ref({ types: [], timeout: 10 })
const friendForm = ref({ field: 'friend' })
const filterDialog = ref({ visible: false, index: -1, conditions: [], mode: 'all' })
const contextMenu = ref({ visible: false, x: 0, y: 0, index: -1 })

let idSeq = 0
let advancedTimer = null
let previewVersion = 0

const previewMessages = computed(() => previewResult.value.messages || [])
const warnings = computed(() => previewResult.value.warnings || [])
const emojiMap = computed(() =>
  Object.fromEntries((emojiCatalog.value.default || []).map((item) => [item.name, item])),
)
const functionDialogTitle = computed(() => {
  const { kind, editing } = functionDialog.value
  const name = { hitokoto: '一言', friend: '用户信息', datetime: '日期时间' }[kind]
  return (editing ? '编辑' : '插入') + name
})
const friendOptions = computed(() => {
  const names = new Set()
  for (const account of props.config.accounts || []) {
    for (const item of [...(account.targets || []), ...(account.conversations || [])]) {
      if (item) names.add(String(item))
    }
  }
  return [...names]
})
const accountOptions = computed(() =>
  (props.config.accounts || [])
    .map((account) => ({
      label: account.username
        ? `${account.username}${account.unique_id ? ` (${account.unique_id})` : ''}`
        : account.unique_id || '未命名账号',
      value: String(account.unique_id || '').trim(),
    }))
    .filter((item) => item.value),
)

function newId() {
  idSeq += 1
  return `m${idSeq}_${Date.now().toString(36)}`
}

function buildContext() {
  const account = (props.config.accounts || []).find(
    (item) => String(item.unique_id || '').trim() === selectedAccount.value,
  )
  const friend = account?.targets?.[0] || '示例好友'
  return {
    friend,
    remark: '示例备注',
    nickname: friend,
    douyin_id: '示例抖音号',
    uid: '示例 UID',
    account_unique_id: selectedAccount.value,
    unique_id: selectedAccount.value,
  }
}

async function loadEmoji() {
  try {
    emojiCatalog.value = await py('emoji_catalog')
  } catch (e) {
    ElMessage({ type: 'warning', message: `表情加载失败：${String(e.message || e)}` })
  }
}

async function initTemplate() {
  loading.value = true
  try {
    const parsed = await py('message_template_parse', {
      template: props.config.message_template || '',
    })
    if (parsed.ok) {
      blocks.value = parsed.blocks || []
      mode.value = 'standard'
      await refreshStandardPreview(false)
    } else {
      advancedTemplate.value = props.config.message_template || ''
      mode.value = 'advanced'
      await refreshAdvancedPreview()
    }
  } finally {
    loading.value = false
  }
}

async function refreshStandardPreview(emitChange = true) {
  const version = ++previewVersion
  const snapshot = JSON.parse(JSON.stringify(blocks.value))
  standardBusy.value = true
  try {
    const res = await py('message_template_preview', {
      blocks: snapshot,
      context: buildContext(),
      apply_conditions: Boolean(selectedAccount.value),
    })
    if (version !== previewVersion) return
    previewResult.value = res
    if (res.template !== undefined) props.config.message_template = res.template
    if (emitChange) emit('change')
  } catch (e) {
    ElMessage({ type: 'error', message: `模板预览失败：${String(e.message || e)}` })
  } finally {
    if (version === previewVersion) standardBusy.value = false
  }
}

async function refreshAdvancedPreview() {
  const version = ++previewVersion
  try {
    const res = await py('message_template_preview', {
      template: advancedTemplate.value,
      context: buildContext(),
      apply_conditions: Boolean(selectedAccount.value),
    })
    if (version !== previewVersion) return
    previewResult.value = res
  } catch (e) {
    ElMessage({ type: 'error', message: `模板预览失败：${String(e.message || e)}` })
  }
}

async function onAccountChange(value) {
  selectedAccount.value = value || ''
  await refreshCurrentPreview()
}

async function refreshCurrentPreview() {
  if (mode.value === 'standard') await refreshStandardPreview(false)
  else await refreshAdvancedPreview()
}

async function refreshHitokoto() {
  if (refreshingHitokoto.value) return
  refreshingHitokoto.value = true
  try {
    await py('refresh_preview_hitokoto')
    await refreshCurrentPreview()
    ElMessage({ type: 'success', message: '一言已刷新' })
  } catch (e) {
    ElMessage({ type: 'error', message: `一言刷新失败：${String(e.message || e)}` })
  } finally {
    refreshingHitokoto.value = false
  }
}

function addBlock(block) {
  blocks.value.push({
    id: newId(),
    conditions: [],
    condition_mode: 'all',
    ...block,
  })
  refreshStandardPreview(true)
}

function addSticker(item) {
  addBlock({ type: 'sticker', name: item.name, category: '' })
}

function insertTextEmoji(item) {
  richInput.value?.insertEmoji(item)
  draftEmpty.value = richInput.value?.isEmpty() ?? false
}

function sendText() {
  const segments = richInput.value?.getSegments() || []
  if (!segments.length) return
  addBlock({ type: 'text', segments })
  richInput.value?.clear()
  draftEmpty.value = true
  chatPreview.value?.scrollToBottom()
}

function pickLocalImage() {
  fileMenuVisible.value = false
  fileInput.value?.click()
}

async function onFileSelected(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 10 * 1024 * 1024) {
    ElMessage({ type: 'warning', message: '图片不能超过 10MB' })
    return
  }
  const content = await new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = reject
    reader.readAsDataURL(file)
  })
  try {
    const saved = await py('save_message_media', { filename: file.name, content })
    addBlock({ type: 'image', path: saved.path, alt: file.name })
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  }
}

function openImageDialog() {
  fileMenuVisible.value = false
  imageDialog.value = { visible: true, url: '', alt: '' }
}

function addOnlineImage() {
  const url = imageDialog.value.url.trim()
  if (!url) {
    ElMessage({ type: 'warning', message: '请填写图片链接' })
    return
  }
  addBlock({ type: 'image', path: url, alt: imageDialog.value.alt })
  imageDialog.value.visible = false
}

function openVideoDialog() {
  videoDialog.value = { visible: true, url: '', source: 'hot' }
}

function addVideo() {
  const { source } = videoDialog.value
  const url = source === 'url' ? videoDialog.value.url.trim() : ''
  if (source === 'url' && !/^https?:\/\/(?:(?:www\.|m\.)?douyin\.com\/(?:share\/)?video\/\d+|v\.douyin\.com\/[\w-]+)\/?(?:[?#].*)?$/i.test(url)) {
    ElMessage.warning('请输入有效的抖音视频链接或短链接')
    return
  }
  addBlock({ type: 'video', url, video_type: url ? '' : source, count: 1 })
  videoDialog.value.visible = false
}

const friendFieldLabels = {
  friend: '好友昵称',
  remark: '好友备注',
  nickname: '好友抖音昵称',
  douyin_id: '抖音号',
  uid: '好友 UID',
}
const nowKindLabels = {
  date: '日期',
  time: '时间',
  datetime: '日期时间',
  weekday: '星期',
  lunar: '农历',
  year: '年',
  month: '月',
  day: '日',
  hour: '小时',
  minute: '分钟',
  second: '秒',
  timestamp: '时间戳',
}

function openFunction(kind) {
  moreVisible.value = false
  if (kind === 'hitokoto') {
    hitokotoForm.value = { types: [], timeout: 10 }
  } else if (kind === 'friend') {
    friendForm.value = { field: 'friend' }
  } else {
    nowForm.value = {
      kind: 'date',
      format: '',
      offset_days: 0,
      tz: '',
      lunar_style: 'chinese',
    }
  }
  functionDialog.value = { visible: true, kind, editing: null }
}

function editFunction(payload) {
  const meta = payload?.meta || {}
  if (meta.type === 'hitokoto') {
    hitokotoForm.value = {
      types: Array.isArray(meta.types) ? [...meta.types] : [],
      timeout: meta.timeout || 10,
    }
    functionDialog.value = { visible: true, kind: 'hitokoto', editing: payload.element }
    return
  }
  if (meta.type === 'friend') {
    friendForm.value = { field: meta.field || 'friend' }
    functionDialog.value = { visible: true, kind: 'friend', editing: payload.element }
    return
  }
  const params = meta.params || {}
  nowForm.value = {
    kind: params.kind || 'date',
    format: params.format || '',
    offset_days: params.offset_days || 0,
    tz: params.tz || '',
    lunar_style: params.lunar_style || 'chinese',
  }
  functionDialog.value = { visible: true, kind: 'datetime', editing: payload.element }
}

function applyFunction() {
  let expr = ''
  let label = ''
  let meta = null
  if (functionDialog.value.kind === 'hitokoto') {
    const parts = []
    if (hitokotoForm.value.types.length) {
      parts.push(`types=${JSON.stringify(hitokotoForm.value.types)}`)
    }
    parts.push(`timeout=${hitokotoForm.value.timeout || 10}`)
    expr = `hitokoto(${parts.join(', ')})`
    label = '一言'
    meta = {
      type: 'hitokoto',
      types: [...hitokotoForm.value.types],
      timeout: hitokotoForm.value.timeout || 10,
    }
  } else if (functionDialog.value.kind === 'friend') {
    const field = friendForm.value.field
    expr = field
    label = friendFieldLabels[field] || field
    meta = { type: 'friend', field }
  } else {
    const form = nowForm.value
    const parts = [`kind=${JSON.stringify(form.kind)}`]
    if (form.format) parts.push(`format=${JSON.stringify(form.format)}`)
    if (form.offset_days) parts.push(`offset_days=${form.offset_days}`)
    if (form.tz) parts.push(`tz=${JSON.stringify(form.tz)}`)
    if (form.kind === 'lunar') parts.push(`lunar_style=${JSON.stringify(form.lunar_style)}`)
    expr = `now(${parts.join(', ')})`
    label = nowKindLabels[form.kind] || '日期时间'
    meta = {
      type: 'now',
      params: {
        kind: form.kind,
        format: form.format,
        offset_days: form.offset_days,
        tz: form.tz,
        lunar_style: form.lunar_style,
      },
    }
  }
  const editing = functionDialog.value.editing
  if (editing) richInput.value?.replaceFunction(editing, expr, label, meta)
  else richInput.value?.insertFunction(expr, label, meta)
  draftEmpty.value = richInput.value?.isEmpty() ?? false
  functionDialog.value.visible = false
}

function onAdvancedInput() {
  props.config.message_template = advancedTemplate.value
  emit('change')
  if (advancedTimer) clearTimeout(advancedTimer)
  advancedTimer = setTimeout(refreshAdvancedPreview, 500)
}

async function onModeChange(nextMode) {
  if (nextMode === mode.value || standardBusy.value || loading.value) return
  clearTimeout(advancedTimer)
  if (nextMode === 'advanced') {
    mode.value = 'advanced'
    advancedTemplate.value = props.config.message_template || ''
    await refreshAdvancedPreview()
    return
  }
  let parsed
  loading.value = true
  const template = advancedTemplate.value
  try {
    parsed = await py('message_template_parse', { template })
    if (template !== advancedTemplate.value) return
    if (!parsed.ok) throw new Error(parsed.error || '含高级语法')
  } catch (e) {
    ElMessage.warning('无法切回普通模式：' + (e.message || e))
    return
  } finally {
    loading.value = false
  }
  blocks.value = parsed.blocks || []
  mode.value = 'standard'
  await refreshStandardPreview(false)
}

function openContextMenu(event, message) {
  if (mode.value !== 'standard') return
  contextMenu.value = {
    visible: true,
    x: Math.min(event.clientX, window.innerWidth - 160),
    y: Math.min(event.clientY, window.innerHeight - 100),
    index: Number.isInteger(message.block_index) ? message.block_index : -1,
  }
}

function closeContextMenu() {
  contextMenu.value.visible = false
}

function deleteMessage() {
  const index = contextMenu.value.index
  contextMenu.value.visible = false
  if (index < 0 || index >= blocks.value.length) return
  blocks.value.splice(index, 1)
  refreshStandardPreview(true)
}

function openFilter() {
  const index = contextMenu.value.index
  contextMenu.value.visible = false
  if (index < 0 || index >= blocks.value.length) return
  const block = blocks.value[index]
  filterDialog.value = {
    visible: true,
    index,
    conditions: JSON.parse(JSON.stringify(block.conditions || [])),
    mode: block.condition_mode || 'all',
  }
}

function applyFilter(payload) {
  const index = filterDialog.value.index
  if (index < 0 || index >= blocks.value.length) return
  blocks.value[index].conditions = payload.conditions || []
  blocks.value[index].condition_mode = payload.condition_mode || 'all'
  refreshStandardPreview(true)
}

onMounted(async () => {
  window.addEventListener('click', closeContextMenu)
  await loadEmoji()
  await initTemplate()
})

onUnmounted(() => {
  window.removeEventListener('click', closeContextMenu)
  if (advancedTimer) clearTimeout(advancedTimer)
})
</script>

<style scoped>
.message-template-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 108px);
  min-height: 520px;
  gap: 12px;
}

.warning-bar {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 10px;
  border-radius: 6px;
  background: #fff7ed;
  color: #9a3412;
  font-size: 12px;
  line-height: 1.5;
}

.standard-layout,
.advanced-layout {
  flex: 1;
  min-height: 0;
}

.standard-chat {
  display: flex;
  flex-direction: column;
  height: 100%;
  gap: 10px;
}

.standard-chat :deep(.chat-preview) {
  flex: 1;
  min-height: 0;
}

.composer {
  flex: 0 0 auto;
  padding: 0 2px 2px;
}

.composer-box {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 14px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.composer-box :deep(.rich-input) {
  flex: 1;
  min-width: 0;
  padding: 4px 2px;
}

.composer-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: 0 0 auto;
}

.tool-btn,
.send-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--vg-fg-3);
  cursor: pointer;
}

.tool-btn:hover {
  background: var(--vg-bg-hover);
  color: var(--vg-fg);
}

.send-btn {
  margin-left: 2px;
  border-radius: 50%;
  background: #fe2c55;
  color: #fff;
}

.send-btn:disabled {
  background: var(--vg-bg-active);
  color: var(--vg-fg-4);
  cursor: default;
}

.tool-menu {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 4px;
}

.tool-menu button {
  padding: 7px 9px;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: #303133;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}

.tool-menu button:hover {
  background: #f2f3f5;
}

.function-menu {
  max-height: 320px;
  overflow-y: auto;
}

.advanced-layout {
  display: flex;
  gap: 14px;
}

.editor-pane,
.preview-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
  border-radius: 10px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.editor-pane {
  flex: 1 1 54%;
}

.preview-pane {
  flex: 1 1 46%;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--vg-border-soft);
  color: var(--vg-fg);
  font-size: 12px;
  font-weight: 600;
}

.pane-hint {
  color: var(--vg-fg-4);
  font-size: 10.5px;
  font-weight: 400;
}

.advanced-editor {
  flex: 1;
  min-height: 0;
  width: 100%;
  padding: 12px;
  border: none;
  outline: none;
  resize: none;
  background: var(--vg-bg);
  color: var(--vg-fg-2);
  font-family: var(--vg-mono);
  font-size: 12.5px;
  line-height: 1.7;
}

.advanced-editor::placeholder {
  color: var(--vg-fg-4);
}

.preview-pane :deep(.chat-preview) {
  height: 100%;
}

.dialog-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dialog-form > label {
  margin-top: 2px;
  color: #606266;
  font-size: 12px;
}

.dialog-form .full {
  width: 100%;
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

.message-menu {
  position: fixed;
  z-index: 3000;
  display: flex;
  gap: 2px;
  padding: 6px;
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 8px 28px rgba(0, 0, 0, 0.16), 0 0 0 1px rgba(0, 0, 0, 0.06);
}

.message-menu button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 3px;
  min-width: 56px;
  padding: 7px 8px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: #303133;
  font-size: 11.5px;
  cursor: pointer;
}

.message-menu button:hover {
  background: #f2f3f5;
}

.message-menu button.danger {
  color: #d93025;
}

:global(.el-popover.el-popper.emoji-popover) {
  padding: 0 !important;
  border: 0 !important;
  border-radius: 10px;
  overflow: hidden;
  background: transparent !important;
  box-shadow: 0 6px 24px rgba(0, 0, 0, 0.12);
}

@media (max-width: 900px) {
  .advanced-layout {
    flex-direction: column;
  }

  .editor-pane,
  .preview-pane {
    flex: 1 1 50%;
  }
}
</style>
