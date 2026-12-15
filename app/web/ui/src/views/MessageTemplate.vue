<template>
  <div class="message-template-page">
    <div v-show="mode === 'standard'" class="standard-layout">
      <div class="standard-chat">
        <ChatPreview
          ref="chatPreview"
          :messages="previewMessages"
          :emoji-map="emojiMap"
          sortable
          @message-contextmenu="openContextMenu"
          @message-reorder="reorderMessages"
          @expr-toggle="toggleExpr"
          @warning-open="openWarningDialog"
        >
          <template #head>
            <ChatHeader
              :accounts="accountOptions"
              :account="selectedAccount"
              :mode="mode"
              :functions-expanded="allExprsExpanded"
              :has-functions="hasExprParts"
              :syncing="standardBusy || loading"
              :warning-count="warningItems.length"
              @account-change="onAccountChange"
              @mode-change="onModeChange"
              @toggle-functions="toggleAllExprs"
              @open-warnings="openWarningDialog()"
              @test-send="openTestSendDialog"
            />
          </template>
        </ChatPreview>

        <div class="composer">
          <div v-if="editingIndex >= 0" class="editing-bar">
            <span>正在编辑消息</span>
            <button type="button" @click="cancelEdit">取消</button>
          </div>
          <div class="composer-box">
            <RichInput
              ref="richInput"
              placeholder="发送消息"
              :emoji-map="emojiMap"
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
                  <button type="button" @click="openFunction('news')">热点新闻</button>
                  <button type="button" @click="openFunction('weather')">天气</button>
                  <button type="button" @click="openFunction('friend')">用户信息</button>
                </div>
              </el-popover>

              <button
                type="button"
                class="send-btn"
                :disabled="draftEmpty"
                :title="editingIndex >= 0 ? '保存' : '发送'"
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
      <div class="advanced-head">
        <ChatHeader
          :accounts="accountOptions"
          :account="selectedAccount"
          :mode="mode"
          :functions-expanded="allExprsExpanded"
          :has-functions="hasExprParts"
          :syncing="loading"
          :warning-count="warningItems.length"
          @account-change="onAccountChange"
          @mode-change="onModeChange"
          @toggle-functions="toggleAllExprs"
          @open-warnings="openWarningDialog()"
          @test-send="openTestSendDialog"
        />
      </div>
      <el-splitter class="advanced-split" :layout="narrow ? 'vertical' : 'horizontal'">
        <el-splitter-panel size="54%" min="28%">
          <div class="editor-pane">
            <TemplateCodeEditor
              v-model="advancedTemplate"
              placeholder="在这里直接编辑消息模板"
              @input="onAdvancedInput"
            />
          </div>
        </el-splitter-panel>
        <el-splitter-panel min="28%">
          <div class="preview-pane">
            <ChatPreview
              :messages="previewMessages"
              :emoji-map="emojiMap"
              @expr-toggle="toggleExpr"
              @warning-open="openWarningDialog"
            />
          </div>
        </el-splitter-panel>
      </el-splitter>
    </div>

    <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/gif,image/webp" hidden @change="onFileSelected" />

    <el-dialog
      v-model="imageDialog.visible"
      :title="imageDialog.index >= 0 ? '编辑图片' : '添加在线图片'"
      width="460px"
    >
      <div class="dialog-form">
        <label>图片链接</label>
        <el-input v-model="imageDialog.url" placeholder="https://..." />
        <label>图片描述（可选）</label>
        <el-input v-model="imageDialog.alt" placeholder="图片描述" />
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="imageDialog.visible = false">取消</button>
        <button class="dialog-btn primary" @click="addOnlineImage">
          {{ imageDialog.index >= 0 ? '保存' : '添加' }}
        </button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="videoDialog.visible"
      :title="videoDialog.index >= 0 ? '编辑视频分享' : '添加视频分享'"
      width="480px"
    >
      <div class="dialog-form">
        <label>视频来源</label>
        <el-select v-model="videoDialog.source" class="full">
          <el-option label="喜欢" value="liked" />
          <el-option label="热门" value="hot" />
          <el-option label="指定视频链接" value="url" />
        </el-select>
        <template v-if="videoDialog.source === 'url'">
          <label>视频链接</label>
          <el-input v-model="videoDialog.url" placeholder="https://www.douyin.com/video/..." />
        </template>
        <template v-else>
          <label>筛选关键词（可选）</label>
          <el-select
            v-model="videoDialog.tags"
            multiple
            filterable
            allow-create
            default-first-option
            class="full"
            placeholder="输入关键词后回车添加，留空表示不筛选"
          >
            <el-option v-for="word in videoDialog.tags" :key="word" :label="word" :value="word" />
          </el-select>
          <span class="video-dialog-hint">{{ videoSourceHint }}</span>
        </template>
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="videoDialog.visible = false">取消</button>
        <button class="dialog-btn primary" @click="addVideo">
          {{ videoDialog.index >= 0 ? '保存' : '添加' }}
        </button>
      </template>
    </el-dialog>

    <el-dialog v-model="stickerDialog.visible" title="编辑表情" width="420px">
      <div class="dialog-form">
        <label>动态表情</label>
        <el-select v-model="stickerDialog.name" filterable class="full" placeholder="选择表情">
          <el-option
            v-for="item in emojiCatalog.dynamic || []"
            :key="item.name"
            :label="item.name"
            :value="item.name"
          />
        </el-select>
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="stickerDialog.visible = false">取消</button>
        <button class="dialog-btn primary" @click="saveSticker">保存</button>
      </template>
    </el-dialog>

    <el-dialog v-model="functionDialog.visible" :title="functionDialogTitle" width="480px">
      <div v-if="functionDialog.kind === 'hitokoto'" class="dialog-form">
        <label>一言类型</label>
        <el-checkbox-group v-model="hitokotoForm.types">
          <el-checkbox v-for="item in HITOKOTO_TYPE_OPTIONS" :key="item" :value="item">{{ item }}</el-checkbox>
        </el-checkbox-group>
        <label>超时（秒）</label>
        <el-input-number v-model="hitokotoForm.timeout" :min="1" :max="30" />
      </div>
      <div v-else-if="functionDialog.kind === 'news'" class="dialog-form">
        <label>平台（可多选）</label>
        <el-select
          v-model="newsForm.types"
          multiple
          filterable
          clearable
          collapse-tags
          collapse-tags-tooltip
          :max-collapse-tags="3"
          placeholder="请选择热榜平台"
          class="full"
        >
          <el-option
            v-for="item in NEWS_TYPE_OPTIONS"
            :key="item.value"
            :label="`${item.label}（${item.value}）`"
            :value="item.value"
          />
        </el-select>
        <label>每平台条数</label>
        <el-input-number v-model="newsForm.limit" :min="1" :max="10" />
        <label>超时（秒）</label>
        <el-input-number v-model="newsForm.timeout" :min="1" :max="30" />
      </div>
      <div v-else-if="functionDialog.kind === 'weather'" class="dialog-form">
        <label>城市</label>
        <el-input v-model="weatherForm.city" placeholder="例如：北京" />
        <label>超时（秒）</label>
        <el-input-number v-model="weatherForm.timeout" :min="1" :max="30" />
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

    <el-dialog v-model="testSend.visible" title="测试发送" width="440px">
      <div class="dialog-form">
        <label>账号</label>
        <el-select
          v-model="testSend.account"
          class="full"
          placeholder="请选择账号"
          @change="onTestSendAccountChange"
        >
          <el-option
            v-for="item in accountOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <label>好友</label>
        <el-select
          v-model="testSend.friend"
          class="full"
          filterable
          allow-create
          default-first-option
          :disabled="!testSend.account"
          :placeholder="testSendFriendPlaceholder"
        >
          <el-option
            v-for="name in testSendFriendOptions"
            :key="name"
            :label="name"
            :value="name"
          />
        </el-select>
        <p class="test-send-hint">立即使用当前消息模板内容向所选好友发送一条测试消息，不会修改已配置的目标好友。</p>
      </div>
      <template #footer>
        <button class="dialog-btn secondary" @click="testSend.visible = false">取消</button>
        <button
          class="dialog-btn primary"
          :disabled="testSendSending || !testSend.account || !testSend.friend"
          @click="confirmTestSend"
        >
          {{ testSendSending ? '发送中…' : '立即发送' }}
        </button>
      </template>
    </el-dialog>

    <MessageWarningDialog
      v-model="warningDialog.visible"
      :warnings="warningItems"
      :selected-id="warningDialog.selectedId"
    />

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
      <button type="button" @click="editMessage">
        <Pencil :size="18" />
        <span>编辑</span>
      </button>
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
import { ArrowUp, Filter, Folder, MoreHorizontal, Pencil, Smile, Trash2, Video } from '@lucide/vue'
import { on, py } from '../api'
import ChatHeader from './message/ChatHeader.vue'
import ChatPreview from './message/ChatPreview.vue'
import EmojiPicker from './message/EmojiPicker.vue'
import FilterDialog from './message/FilterDialog.vue'
import MessageWarningDialog from './message/MessageWarningDialog.vue'
import RichInput from './message/RichInput.vue'
import TemplateCodeEditor from './message/TemplateCodeEditor.vue'

const props = defineProps({
  config: { type: Object, required: true },
  options: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['change'])

const mode = ref('standard')
const narrow = ref(false)
const blocks = ref([])
const advancedTemplate = ref('')
const previewResult = ref({ messages: [], warnings: [], error: '' })
const selectedAccount = ref('')
const emojiCatalog = ref({ default: [], dynamic: [] })
const loading = ref(false)
const standardBusy = ref(false)
const exprState = ref({})
const exprOutputCache = ref({})
const exprLoading = ref({})
const draftEmpty = ref(true)
const richInput = ref(null)
const chatPreview = ref(null)
const fileInput = ref(null)

const fileMenuVisible = ref(false)
const emojiVisible = ref(false)
const moreVisible = ref(false)

const editingIndex = ref(-1)
const imageDialog = ref({ visible: false, index: -1, url: '', alt: '' })
const videoDialog = ref({ visible: false, index: -1, url: '', source: 'hot', tags: [] })
const stickerDialog = ref({ visible: false, index: -1, name: '' })
const functionDialog = ref({ visible: false, kind: 'datetime', editing: null })
const nowForm = ref({ kind: 'date', format: '', offset_days: 0, tz: '', lunar_style: 'chinese' })
const hitokotoForm = ref({ types: [], timeout: 10 })
const newsForm = ref({ types: ['sina-news'], limit: 5, timeout: 12 })
const weatherForm = ref({ city: '', timeout: 12 })
const friendForm = ref({ field: 'friend' })
const filterDialog = ref({ visible: false, index: -1, conditions: [], mode: 'all' })
const contextMenu = ref({ visible: false, x: 0, y: 0, index: -1 })
const warningDialog = ref({ visible: false, selectedId: '' })
const testSend = ref({ visible: false, account: '', friend: '' })
const testSendSending = ref(false)

const HITOKOTO_TYPE_OPTIONS = [
  '动画',
  '漫画',
  '游戏',
  '文学',
  '原创',
  '来自网络',
  '影视',
  '诗词',
  '哲学',
  '抖机灵',
  '其他',
]

const NEWS_TYPE_OPTIONS = [
  { value: 'bilibili', label: '哔哩哔哩' },
  { value: 'acfun', label: 'A站' },
  { value: 'weibo', label: '微博热搜' },
  { value: 'zhihu', label: '知乎热榜' },
  { value: 'zhihu-daily', label: '知乎日报' },
  { value: 'douyin', label: '抖音' },
  { value: 'xiaohongshu', label: '小红书' },
  { value: 'kuaishou', label: '快手' },
  { value: 'douban-movie', label: '豆瓣电影' },
  { value: 'douban-group', label: '豆瓣小组' },
  { value: 'tieba', label: '百度贴吧' },
  { value: 'hupu', label: '虎扑' },
  { value: 'ngabbs', label: 'NGA论坛' },
  { value: 'v2ex', label: 'V2EX' },
  { value: '52pojie', label: '吾爱破解' },
  { value: 'coolapk', label: '酷安' },
  { value: 'baidu', label: '百度热搜' },
  { value: 'thepaper', label: '澎湃新闻' },
  { value: 'toutiao', label: '今日头条' },
  { value: 'qq-news', label: '腾讯新闻' },
  { value: 'sina', label: '新浪热搜' },
  { value: 'sina-news', label: '新浪新闻' },
  { value: 'netease-news', label: '网易新闻' },
  { value: 'huxiu', label: '虎嗅' },
  { value: 'ifanr', label: '爱范儿' },
  { value: 'sspai', label: '少数派' },
  { value: 'ithome', label: 'IT之家' },
  { value: 'ithome-xijiayi', label: 'IT之家喜加一' },
  { value: 'juejin', label: '掘金' },
  { value: 'jianshu', label: '简书' },
  { value: 'guokr', label: '果壳' },
  { value: '36kr', label: '36氪' },
  { value: '51cto', label: '51CTO' },
  { value: 'csdn', label: 'CSDN' },
  { value: 'nodeseek', label: 'NodeSeek' },
  { value: 'nodeseek-hot', label: 'NodeSeek 热门' },
  { value: 'hellogithub', label: 'HelloGitHub' },
  { value: 'lol', label: '英雄联盟' },
  { value: 'genshin', label: '原神' },
  { value: 'honkai', label: '崩坏3' },
  { value: 'starrail', label: '星穹铁道' },
  { value: 'netease-music', label: '网易云音乐热歌榜' },
  { value: 'qq-music', label: 'QQ音乐热歌榜' },
  { value: 'weread', label: '微信读书' },
  { value: 'qidian-finish', label: '起点完本榜' },
  { value: 'fanqie-finish', label: '番茄完结榜' },
  { value: 'jjwxc-finish', label: '晋江完结榜' },
  { value: 'weatheralarm', label: '天气预警' },
  { value: 'earthquake', label: '地震速报' },
  { value: 'history', label: '历史上的今天' },
]
const NEWS_TYPE_LABELS = Object.fromEntries(NEWS_TYPE_OPTIONS.map((item) => [item.value, item.label]))
const NEWS_TYPE_CODES = new Set(NEWS_TYPE_OPTIONS.map((item) => item.value))

let idSeq = 0
let advancedTimer = null
let previewVersion = 0
let narrowMedia = null
let unsubscribeTestSend = null

const previewMessages = computed(() =>
  (previewResult.value.messages || []).map((message, messageIndex) => {
    if (message.kind !== 'text' || !Array.isArray(message.parts)) return message
    return {
      ...message,
      parts: message.parts.map((part, partIndex) => {
        if (part.type !== 'expr') return part
        const meta = expressionMeta(part.expr)
        const exprKey = `${messageIndex}:${partIndex}`
        const needsNetwork = Boolean(part.network) || ['hitokoto', 'news', 'weather'].includes(meta.meta?.type)
        const cached = Object.prototype.hasOwnProperty.call(exprOutputCache.value, part.expr)
          ? exprOutputCache.value[part.expr]
          : null
        return {
          ...part,
          exprKey,
          label: meta.label || part.expr || '',
          needsNetwork,
          expanded: Object.prototype.hasOwnProperty.call(exprState.value, exprKey)
            ? Boolean(exprState.value[exprKey])
            : true,
          loading: Boolean(exprLoading.value[part.expr]),
          text: cached ?? part.text ?? '',
        }
      }),
    }
  }),
)
const exprParts = computed(() => {
  const parts = []
  for (const message of previewMessages.value) {
    for (const part of message.parts || []) {
      if (part.type === 'expr') parts.push(part)
    }
  }
  return parts
})
const hasExprParts = computed(() => exprParts.value.length > 0)
const allExprsExpanded = computed(
  () => exprParts.value.length > 0 && exprParts.value.every((part) => part.expanded),
)
const warningItems = computed(() => {
  const items = previewResult.value.warning_items || []
  if (items.length) return items
  return (previewResult.value.warnings || []).map((message, index) => ({
    id: `legacy-${index}`,
    title: '提示',
    message: String(message),
    detail: String(message),
    block_index: null,
    block_id: '',
    kind: 'info',
  }))
})

function openWarningDialog(warningId = '') {
  const items = warningItems.value
  if (!items.length) return
  const target = items.find((item) => item.id === warningId) || items[0]
  warningDialog.value = { visible: true, selectedId: target.id }
}

function openTestSendDialog() {
  testSend.value = { visible: true, account: selectedAccount.value || '', friend: '' }
}

function onTestSendAccountChange() {
  testSend.value.friend = ''
}

async function currentTemplateSnapshot() {
  if (mode.value === 'advanced') return advancedTemplate.value
  const res = await py('message_template_serialize', { blocks: blocks.value })
  return String(res?.template ?? props.config.message_template ?? '')
}

async function confirmTestSend() {
  const uniqueId = String(testSend.value.account || '').trim()
  const friend = String(testSend.value.friend || '').trim()
  if (!uniqueId) {
    ElMessage({ type: 'warning', message: '请选择账号' })
    return
  }
  if (!friend) {
    ElMessage({ type: 'warning', message: '请选择好友' })
    return
  }
  if (testSendSending.value) return
  testSendSending.value = true
  try {
    const template = await currentTemplateSnapshot()
    await py('message_template_test_send', { unique_id: uniqueId, friend, template })
    testSend.value.visible = false
    ElMessage({ type: 'success', message: `已开始向「${friend}」测试发送` })
  } catch (e) {
    ElMessage({ type: 'error', message: String(e.message || e) })
  } finally {
    testSendSending.value = false
  }
}
const emojiMap = computed(() =>
  Object.fromEntries((emojiCatalog.value.default || []).map((item) => [item.name, item])),
)
const functionDialogTitle = computed(() => {
  const { kind, editing } = functionDialog.value
  const name = {
    hitokoto: '一言',
    news: '热点新闻',
    weather: '天气',
    friend: '用户信息',
    datetime: '日期时间',
  }[kind]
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
const testSendFriendOptions = computed(() => {
  const accountId = String(testSend.value.account || '').trim()
  const account = (props.config.accounts || []).find(
    (item) => String(item.unique_id || '').trim() === accountId,
  )
  if (!account) return []
  const names = []
  const seen = new Set()
  for (const item of [...(account.targets || []), ...(account.conversations || [])]) {
    const name = String(item || '').trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    names.push(name)
  }
  return names
})
const testSendFriendPlaceholder = computed(() => {
  if (!testSend.value.account) return '请先选择账号'
  if (testSendFriendOptions.value.length) return '选择账号下的好友'
  return '该账号暂无好友列表，可输入好友名后回车'
})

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
    exprState.value = {}
    loadNetworkExprs(res.messages)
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
    exprState.value = {}
    loadNetworkExprs(res.messages)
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

function findExprPart(exprKey) {
  for (const message of previewMessages.value) {
    for (const part of message.parts || []) {
      if (part.type === 'expr' && part.exprKey === exprKey) return part
    }
  }
  return null
}

function networkExprsFromMessages(messages) {
  const exprs = new Set()
  for (const message of messages || []) {
    if (message.kind !== 'text' || !Array.isArray(message.parts)) continue
    for (const part of message.parts) {
      if (part.type !== 'expr') continue
      const needsNetwork = Boolean(part.network) || ['hitokoto', 'news', 'weather'].includes(expressionMeta(part.expr).meta?.type)
      if (needsNetwork) exprs.add(part.expr)
    }
  }
  return exprs
}

function loadNetworkExprs(messages) {
  for (const expr of networkExprsFromMessages(messages)) {
    loadExprOutput(expr)
  }
}

async function loadExprOutput(expr) {
  if (!expr) return
  if (Object.prototype.hasOwnProperty.call(exprOutputCache.value, expr)) return
  if (exprLoading.value[expr]) return
  exprLoading.value = { ...exprLoading.value, [expr]: true }
  try {
    const res = await py('preview_function_value', {
      expr,
      context: buildContext(),
    })
    exprOutputCache.value = {
      ...exprOutputCache.value,
      [expr]: String(res?.text ?? ''),
    }
  } catch (e) {
    exprOutputCache.value = {
      ...exprOutputCache.value,
      [expr]: '[error] 加载失败',
    }
    ElMessage({ type: 'error', message: `函数示例加载失败：${String(e.message || e)}` })
  } finally {
    const next = { ...exprLoading.value }
    delete next[expr]
    exprLoading.value = next
  }
}

function toggleExpr(exprKey) {
  if (!exprKey) return
  const part = findExprPart(exprKey)
  const current = Object.prototype.hasOwnProperty.call(exprState.value, exprKey)
    ? Boolean(exprState.value[exprKey])
    : true
  const next = !current
  exprState.value = { ...exprState.value, [exprKey]: next }
  if (next && part?.needsNetwork) {
    loadExprOutput(part.expr)
  }
}

function toggleAllExprs() {
  const parts = exprParts.value
  if (!parts.length) return
  const target = !allExprsExpanded.value
  const next = { ...exprState.value }
  for (const part of parts) next[part.exprKey] = target
  exprState.value = next
  if (!target) return
  const exprs = new Set(
    parts.filter((part) => part.needsNetwork).map((part) => part.expr),
  )
  for (const expr of exprs) {
    loadExprOutput(expr)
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
  if (editingIndex.value >= 0) {
    const block = blocks.value[editingIndex.value]
    if (!block) {
      cancelEdit()
      return
    }
    blocks.value.splice(editingIndex.value, 1, { ...block, segments })
    cancelEdit()
    refreshStandardPreview(true)
    return
  }
  addBlock({ type: 'text', segments })
  richInput.value?.clear()
  draftEmpty.value = true
  chatPreview.value?.scrollToBottom()
}

function cancelEdit() {
  editingIndex.value = -1
  richInput.value?.clear()
  draftEmpty.value = true
}

function editableSegments(segments) {
  return (segments || []).map((segment) => {
    if (segment.type !== 'expr') return { ...segment }
    const info = expressionMeta(segment.value)
    return { ...segment, label: info.label, meta: info.meta }
  })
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
  imageDialog.value = { visible: true, index: -1, url: '', alt: '' }
}

async function addOnlineImage() {
  let url = imageDialog.value.url.trim()
  if (!url) {
    ElMessage({ type: 'warning', message: '请填写图片链接' })
    return
  }
  if (url.toLowerCase().startsWith('data:')) {
    const match = /^data:(image\/[^;,]+);base64,/i.exec(url)
    const suffixMap = {
      'image/png': 'png',
      'image/jpeg': 'jpg',
      'image/jpg': 'jpg',
      'image/gif': 'gif',
      'image/webp': 'webp',
    }
    const suffix = match ? suffixMap[match[1].toLowerCase()] : ''
    if (!suffix) {
      ElMessage({ type: 'warning', message: '图片 data URL 仅支持 base64 编码的 PNG/JPG/GIF/WebP 图片' })
      return
    }
    try {
      const saved = await py('save_message_media', { filename: `image.${suffix}`, content: url })
      url = saved.path
    } catch (e) {
      ElMessage({ type: 'error', message: String(e.message || e) })
      return
    }
  }
  const index = imageDialog.value.index
  if (index >= 0 && blocks.value[index]) {
    blocks.value[index].path = url
    blocks.value[index].alt = imageDialog.value.alt
    imageDialog.value.visible = false
    refreshStandardPreview(true)
    return
  }
  addBlock({ type: 'image', path: url, alt: imageDialog.value.alt })
  imageDialog.value.visible = false
}

const videoSourceHint = computed(() => {
  const source = videoDialog.value.source === 'liked' ? '发送账号的喜欢列表' : '抖音热点榜'
  const filter = (videoDialog.value.tags || []).length ? '仅保留标题包含任一关键词的视频。' : '未填写关键词时不筛选。'
  return `发送时从${source}中随机选择一条，${filter}`
})

function cleanVideoTags(tags) {
  const result = []
  for (const raw of tags || []) {
    const tag = String(raw || '').trim()
    if (tag && !result.includes(tag)) result.push(tag)
  }
  return result
}

function openVideoDialog() {
  videoDialog.value = { visible: true, index: -1, url: '', source: 'hot', tags: [] }
}

function addVideo() {
  const { source } = videoDialog.value
  const url = source === 'url' ? videoDialog.value.url.trim() : ''
  const tags = url ? [] : cleanVideoTags(videoDialog.value.tags)
  if (source === 'url' && !/^https?:\/\/(?:(?:www\.|m\.)?douyin\.com\/(?:share\/)?video\/\d+|v\.douyin\.com\/[\w-]+)\/?(?:[?#].*)?$/i.test(url)) {
    ElMessage.warning('请输入有效的抖音视频链接或短链接')
    return
  }
  const index = videoDialog.value.index
  if (index >= 0 && blocks.value[index]) {
    blocks.value[index].url = url
    blocks.value[index].video_type = url ? '' : source
    blocks.value[index].tags = tags
    videoDialog.value.visible = false
    refreshStandardPreview(true)
    return
  }
  addBlock({ type: 'video', url, video_type: url ? '' : source, tags, count: 1 })
  videoDialog.value.visible = false
}

function saveSticker() {
  const name = stickerDialog.value.name.trim()
  if (!name) {
    ElMessage({ type: 'warning', message: '请选择表情' })
    return
  }
  const item = (emojiCatalog.value.dynamic || []).find((entry) => entry.name === name)
  const patch = {
    name,
    accessible_name: name,
  }
  if (item?.category !== undefined) patch.category = item.category
  const index = stickerDialog.value.index
  if (index >= 0 && blocks.value[index]) {
    Object.assign(blocks.value[index], patch)
  }
  stickerDialog.value.visible = false
  if (index >= 0) refreshStandardPreview(true)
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

function tokenizeCallArgs(source) {
  const tokens = []
  let index = 0

  function readString(quote) {
    let value = ''
    index += 1
    while (index < source.length) {
      const char = source[index]
      if (char === quote) {
        index += 1
        tokens.push({ type: 'string', value })
        return true
      }
      if (char === '\\') {
        index += 1
        if (index >= source.length) return false
        const escape = source[index]
        const simple = { n: '\n', r: '\r', t: '\t', b: '\b', f: '\f', v: '\v', '\\': '\\', '"': '"', "'": "'" }
        if (escape in simple) {
          value += simple[escape]
          index += 1
          continue
        }
        if (escape === 'u') {
          const hex = source.slice(index + 1, index + 5)
          if (!/^[0-9a-fA-F]{4}$/.test(hex)) return false
          value += String.fromCharCode(parseInt(hex, 16))
          index += 5
          continue
        }
        return false
      }
      value += char
      index += 1
    }
    return false
  }

  while (index < source.length) {
    const char = source[index]
    if (/\s/.test(char)) {
      index += 1
      continue
    }
    if ('(),[]='.includes(char)) {
      tokens.push({ type: 'punct', value: char })
      index += 1
      continue
    }
    if (char === '"' || char === "'") {
      if (!readString(char)) return null
      continue
    }
    const rest = source.slice(index)
    const number = /^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?/.exec(rest)
    if (number) {
      tokens.push({ type: 'number', value: Number(number[0]) })
      index += number[0].length
      continue
    }
    const ident = /^[A-Za-z_][A-Za-z0-9_]*/.exec(rest)
    if (ident) {
      tokens.push({ type: 'ident', value: ident[0] })
      index += ident[0].length
      continue
    }
    return null
  }
  return tokens
}

function parseCallValue(tokens, state) {
  const token = tokens[state.index]
  if (!token) return { ok: false }
  if (token.type === 'string' || token.type === 'number') {
    state.index += 1
    return { ok: true, value: token.value }
  }
  if (token.type === 'ident') {
    state.index += 1
    const lower = token.value.toLowerCase()
    if (lower === 'true') return { ok: true, value: true }
    if (lower === 'false') return { ok: true, value: false }
    if (lower === 'none' || lower === 'null') return { ok: true, value: null }
    return { ok: false }
  }
  if (token.type === 'punct' && token.value === '[') {
    state.index += 1
    const items = []
    while (state.index < tokens.length) {
      const next = tokens[state.index]
      if (next.type === 'punct' && next.value === ']') {
        state.index += 1
        return { ok: true, value: items }
      }
      const item = parseCallValue(tokens, state)
      if (!item.ok) return { ok: false }
      items.push(item.value)
      const separator = tokens[state.index]
      if (separator?.type === 'punct' && separator.value === ',') {
        state.index += 1
        continue
      }
      if (separator?.type === 'punct' && separator.value === ']') {
        state.index += 1
        return { ok: true, value: items }
      }
      return { ok: false }
    }
    return { ok: false }
  }
  return { ok: false }
}

function parseCallExpression(expr) {
  const match = /^([A-Za-z_][A-Za-z0-9_]*)\s*\(([\s\S]*)\)$/.exec(expr)
  if (!match) return null
  const tokens = tokenizeCallArgs(match[2])
  if (!tokens) return null
  const state = { index: 0 }
  const args = []
  const kwargs = {}
  if (!tokens.length) return { name: match[1], args, kwargs }
  while (state.index < tokens.length) {
    const token = tokens[state.index]
    const next = tokens[state.index + 1]
    if (token.type === 'ident' && next?.type === 'punct' && next.value === '=') {
      if (Object.prototype.hasOwnProperty.call(kwargs, token.value)) return null
      state.index += 2
      const parsed = parseCallValue(tokens, state)
      if (!parsed.ok) return null
      kwargs[token.value] = parsed.value
    } else {
      const parsed = parseCallValue(tokens, state)
      if (!parsed.ok) return null
      args.push(parsed.value)
    }
    if (state.index >= tokens.length) break
    const separator = tokens[state.index]
    if (separator.type !== 'punct' || separator.value !== ',') return null
    state.index += 1
  }
  return { name: match[1], args, kwargs }
}

function hitokotoCallMeta(call) {
  if (Object.keys(call.kwargs).some((key) => key !== 'types' && key !== 'timeout')) return null
  if (call.args.length > 1) return null
  if (call.args.length && Object.prototype.hasOwnProperty.call(call.kwargs, 'types')) return null
  let types = call.args.length
    ? call.args[0]
    : Object.prototype.hasOwnProperty.call(call.kwargs, 'types')
      ? call.kwargs.types
      : []
  if (types === null) {
    types = []
  } else if (typeof types === 'string') {
    types = types.split(/[,，]/).map((item) => item.trim()).filter(Boolean)
  } else if (Array.isArray(types)) {
    if (!types.every((item) => typeof item === 'string')) return null
    types = types.map((item) => item.trim()).filter(Boolean)
  } else {
    return null
  }
  let timeout = 10
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'timeout')) {
    const value = call.kwargs.timeout
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return null
    timeout = value
  }
  return { label: '一言', meta: { type: 'hitokoto', types, timeout } }
}

function newsCallMeta(call) {
  if (Object.keys(call.kwargs).some((key) => !['types', 'limit', 'timeout'].includes(key))) return null
  if (call.args.length > 1) return null
  if (call.args.length && Object.prototype.hasOwnProperty.call(call.kwargs, 'types')) return null
  let rawTypes = ['sina-news']
  if (call.args.length) {
    rawTypes = call.args[0]
  } else if (Object.prototype.hasOwnProperty.call(call.kwargs, 'types')) {
    rawTypes = call.kwargs.types
  }
  if (typeof rawTypes === 'string') rawTypes = rawTypes.split(',')
  if (!Array.isArray(rawTypes)) return null
  const types = []
  for (const raw of rawTypes) {
    if (typeof raw !== 'string') return null
    const code = raw.trim()
    if (!code || !NEWS_TYPE_CODES.has(code) || types.includes(code)) continue
    types.push(code)
  }
  if (!types.length) return null
  let limit = 5
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'limit')) {
    limit = call.kwargs.limit
  }
  if (typeof limit !== 'number' || !Number.isFinite(limit) || !Number.isInteger(limit) || limit < 1 || limit > 10) {
    return null
  }
  let timeout = 12
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'timeout')) {
    const value = call.kwargs.timeout
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return null
    timeout = value
  }
  const firstLabel = NEWS_TYPE_LABELS[types[0]] || types[0]
  const label = types.length === 1
    ? `热点新闻·${firstLabel}`
    : `热点新闻·${firstLabel}等${types.length}个平台`
  return { label, meta: { type: 'news', types, limit, timeout } }
}

function weatherCallMeta(call) {
  if (Object.keys(call.kwargs).some((key) => !['city', 'timeout'].includes(key))) return null
  if (call.args.length > 1) return null
  if (call.args.length && Object.prototype.hasOwnProperty.call(call.kwargs, 'city')) return null
  let city = ''
  if (call.args.length) {
    city = call.args[0]
  } else if (Object.prototype.hasOwnProperty.call(call.kwargs, 'city')) {
    city = call.kwargs.city
  }
  if (typeof city !== 'string' || !city.trim()) return null
  city = city.trim()
  let timeout = 12
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'timeout')) {
    const value = call.kwargs.timeout
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return null
    timeout = value
  }
  return { label: `天气·${city}`, meta: { type: 'weather', city, timeout } }
}

function nowCallMeta(call) {
  const allowed = new Set(['kind', 'type', 'format', 'offset_days', 'tz', 'lunar_style'])
  if (Object.keys(call.kwargs).some((key) => !allowed.has(key))) return null
  if (call.args.length > 1) return null
  const hasKind = Object.prototype.hasOwnProperty.call(call.kwargs, 'kind')
  const hasType = Object.prototype.hasOwnProperty.call(call.kwargs, 'type')
  if (call.args.length && (hasKind || hasType)) return null
  let kind = call.args.length ? call.args[0] : 'date'
  if (hasKind) kind = call.kwargs.kind
  if (hasType) {
    if (hasKind && call.kwargs.kind !== call.kwargs.type) return null
    kind = call.kwargs.type
  }
  if (typeof kind !== 'string') return null
  const normalizedKind = kind.trim().toLowerCase()
  if (!Object.prototype.hasOwnProperty.call(nowKindLabels, normalizedKind)) return null
  let format = ''
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'format')) {
    const value = call.kwargs.format
    if (value === null || value === false) format = ''
    else if (typeof value === 'string') format = value
    else return null
  }
  let offsetDays = 0
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'offset_days')) {
    const value = call.kwargs.offset_days
    if (value === null || value === false) offsetDays = 0
    else if (typeof value === 'number' && Number.isFinite(value)) offsetDays = Math.trunc(value)
    else return null
  }
  let tz = ''
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'tz')) {
    const value = call.kwargs.tz
    if (value === null || value === false) tz = ''
    else if (typeof value === 'string') tz = value
    else return null
  }
  let lunarStyle = 'chinese'
  if (Object.prototype.hasOwnProperty.call(call.kwargs, 'lunar_style')) {
    const value = call.kwargs.lunar_style
    if (value === null || value === false) {
      lunarStyle = 'chinese'
    } else if (typeof value === 'string') {
      const normalizedStyle = value.trim().toLowerCase()
      if (!['chinese', 'numeric', 'both'].includes(normalizedStyle)) return null
      lunarStyle = normalizedStyle
    } else {
      return null
    }
  }
  return {
    label: nowKindLabels[normalizedKind] || '日期时间',
    meta: {
      type: 'now',
      params: {
        kind: normalizedKind,
        format,
        offset_days: offsetDays,
        tz,
        lunar_style: lunarStyle,
      },
    },
  }
}

function expressionMeta(value) {
  const expr = String(value || '').trim()
  if (friendFieldLabels[expr]) {
    return { label: friendFieldLabels[expr], meta: { type: 'friend', field: expr } }
  }
  const call = parseCallExpression(expr)
  if (call?.name === 'hitokoto') {
    const info = hitokotoCallMeta(call)
    if (info) return info
  } else if (call?.name === 'news') {
    const info = newsCallMeta(call)
    if (info) return info
  } else if (call?.name === 'weather') {
    const info = weatherCallMeta(call)
    if (info) return info
  } else if (call?.name === 'now') {
    const info = nowCallMeta(call)
    if (info) return info
  }
  return { label: expr, meta: { type: 'raw' } }
}

function openFunction(kind) {
  moreVisible.value = false
  if (kind === 'hitokoto') {
    hitokotoForm.value = { types: [], timeout: 10 }
  } else if (kind === 'news') {
    newsForm.value = { types: ['sina-news'], limit: 5, timeout: 12 }
  } else if (kind === 'weather') {
    weatherForm.value = { city: '', timeout: 12 }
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
  if (meta.type === 'raw') {
    ElMessage.info('该表达式暂不支持普通模式编辑，请在高级模式中修改')
    return
  }
  if (meta.type === 'hitokoto') {
    hitokotoForm.value = {
      types: Array.isArray(meta.types) ? [...meta.types] : [],
      timeout: meta.timeout || 10,
    }
    functionDialog.value = { visible: true, kind: 'hitokoto', editing: payload.element }
    return
  }
  if (meta.type === 'news') {
    newsForm.value = {
      types: Array.isArray(meta.types) && meta.types.length ? [...meta.types] : ['sina-news'],
      limit: meta.limit || 5,
      timeout: meta.timeout || 12,
    }
    functionDialog.value = { visible: true, kind: 'news', editing: payload.element }
    return
  }
  if (meta.type === 'weather') {
    weatherForm.value = { city: meta.city || '', timeout: meta.timeout || 12 }
    functionDialog.value = { visible: true, kind: 'weather', editing: payload.element }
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
  } else if (functionDialog.value.kind === 'news') {
    const types = [...new Set(
      (Array.isArray(newsForm.value.types) ? newsForm.value.types : [])
        .map((code) => String(code || '').trim())
        .filter((code) => NEWS_TYPE_CODES.has(code)),
    )]
    if (!types.length) {
      ElMessage({ type: 'warning', message: '请至少选择一个热榜平台' })
      return
    }
    const limit = Math.max(1, Math.min(10, Math.trunc(Number(newsForm.value.limit) || 5)))
    const timeout = newsForm.value.timeout || 12
    expr = `news(types=${JSON.stringify(types)}, limit=${limit}, timeout=${timeout})`
    const firstLabel = NEWS_TYPE_LABELS[types[0]] || types[0]
    label = types.length === 1
      ? `热点新闻·${firstLabel}`
      : `热点新闻·${firstLabel}等${types.length}个平台`
    meta = { type: 'news', types, limit, timeout }
  } else if (functionDialog.value.kind === 'weather') {
    const city = String(weatherForm.value.city || '').trim()
    if (!city) {
      ElMessage({ type: 'warning', message: '请填写城市名称' })
      return
    }
    const timeout = weatherForm.value.timeout || 12
    expr = `weather(city=${JSON.stringify(city)}, timeout=${timeout})`
    label = `天气·${city}`
    meta = { type: 'weather', city, timeout }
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
  if (editingIndex.value >= 0) cancelEdit()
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
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - 210)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - 100)),
    index: Number.isInteger(message.block_index) ? message.block_index : -1,
  }
}

function closeContextMenu() {
  contextMenu.value.visible = false
}

function blockIndexForMessage(message) {
  if (message?.block_id) {
    const byId = blocks.value.findIndex((block) => block.id === message.block_id)
    if (byId >= 0) return byId
  }
  return Number.isInteger(message?.block_index) ? message.block_index : -1
}

function reorderMessages(from, to) {
  if (mode.value !== 'standard') return
  const messages = previewMessages.value
  const fromBlock = blockIndexForMessage(messages[from])
  const toBlock = blockIndexForMessage(messages[to])
  if (fromBlock < 0 || toBlock < 0 || fromBlock === toBlock) return
  const editingBlock = editingIndex.value >= 0 ? blocks.value[editingIndex.value] : null
  const [moved] = blocks.value.splice(fromBlock, 1)
  blocks.value.splice(toBlock, 0, moved)
  if (editingBlock) editingIndex.value = blocks.value.indexOf(editingBlock)
  refreshStandardPreview(true)
}

function editMessage() {
  const index = contextMenu.value.index
  contextMenu.value.visible = false
  if (index < 0 || index >= blocks.value.length) return
  const block = blocks.value[index]
  if (block.type !== 'text' && editingIndex.value >= 0) cancelEdit()
  if (block.type === 'text') {
    editingIndex.value = index
    richInput.value?.setSegments(editableSegments(block.segments))
    draftEmpty.value = richInput.value?.isEmpty() ?? true
    richInput.value?.focus()
    return
  }
  if (block.type === 'image') {
    imageDialog.value = { visible: true, index, url: block.path || '', alt: block.alt || '' }
    return
  }
  if (block.type === 'video') {
    const source = block.video_type === 'liked' || block.video_type === '我的喜欢' ? 'liked' : 'hot'
    videoDialog.value = {
      visible: true,
      index,
      url: block.url || '',
      source: block.url ? 'url' : source,
      tags: cleanVideoTags(block.tags),
    }
    return
  }
  if (block.type === 'sticker') {
    stickerDialog.value = { visible: true, index, name: block.name || '' }
  }
}

function deleteMessage() {
  const index = contextMenu.value.index
  contextMenu.value.visible = false
  if (index < 0 || index >= blocks.value.length) return
  if (index === editingIndex.value) cancelEdit()
  blocks.value.splice(index, 1)
  if (editingIndex.value > index) editingIndex.value -= 1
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

function syncNarrow(event) {
  narrow.value = event.matches
}

onMounted(async () => {
  window.addEventListener('click', closeContextMenu)
  narrowMedia = window.matchMedia('(max-width: 900px)')
  narrow.value = narrowMedia.matches
  narrowMedia.addEventListener('change', syncNarrow)
  unsubscribeTestSend = on('message_template_test_send', (data) => {
    if (!data) return
    if (data.ok) ElMessage({ type: 'success', message: data.message || '测试发送成功' })
    else ElMessage({ type: 'error', message: data.message || '测试发送失败' })
  })
  await loadEmoji()
  await initTemplate()
})

onUnmounted(() => {
  window.removeEventListener('click', closeContextMenu)
  narrowMedia?.removeEventListener('change', syncNarrow)
  unsubscribeTestSend?.()
  if (advancedTimer) clearTimeout(advancedTimer)
})
</script>

<style scoped>
.message-template-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  gap: 12px;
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
  display: flex;
  flex-direction: column;
  flex: 0 0 auto;
  gap: 6px;
  padding: 0 2px 2px;
}

.editing-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 10px;
  border-radius: 8px;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 12px;
}

.editing-bar button {
  padding: 2px 6px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #1d4ed8;
  font-size: 12px;
  cursor: pointer;
}

.editing-bar button:hover {
  background: rgba(29, 78, 216, 0.1);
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
  flex-direction: column;
  overflow: hidden;
  border-radius: 12px;
  background: var(--vg-bg);
  box-shadow: var(--vg-shadow-card);
}

.advanced-head {
  display: flex;
  align-items: center;
  flex: 0 0 auto;
  min-height: 42px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--vg-border-soft);
  background: var(--vg-bg);
}

.advanced-split {
  flex: 1;
  min-height: 0;
  width: 100%;
}

.advanced-split :deep(.el-splitter-panel) {
  overflow: hidden;
}

.advanced-split :deep(.el-splitter-bar__dragger::before),
.advanced-split :deep(.el-splitter-bar__dragger::after) {
  background-color: var(--vg-border);
}

.editor-pane,
.preview-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  overflow: hidden;
  background: var(--vg-bg);
}

.preview-pane :deep(.chat-preview) {
  height: 100%;
  border-radius: 0;
  box-shadow: none;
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

.video-dialog-hint,
.test-send-hint {
  color: #888;
  font-size: 12px;
  line-height: 1.5;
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

.dialog-btn:disabled {
  opacity: 0.55;
  cursor: default;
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

</style>
