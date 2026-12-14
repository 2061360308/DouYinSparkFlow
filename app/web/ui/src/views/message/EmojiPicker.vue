<template>
  <div class="emoji-picker">
    <div class="emoji-body">
      <div v-if="active === 'dynamic'" class="emoji-grid dynamic-grid">
        <button v-for="item in catalog.dynamic || []" :key="item.name" type="button" class="emoji-cell"
          :title="item.name" @click="$emit('select-dynamic', item)">
          <img :src="item.url" :alt="item.name" loading="lazy" />
          <span>{{ item.name }}</span>
        </button>
        <p v-if="!(catalog.dynamic || []).length" class="empty">暂无动态表情</p>
      </div>
      <div v-else class="emoji-grid text-grid">
        <button v-for="item in catalog.default || []" :key="item.name" type="button" class="emoji-cell text-cell"
          :title="`[${item.name}]`" @click="$emit('select-text', item)">
          <img :src="item.url" :alt="item.name" loading="lazy" />
        </button>
        <p v-if="!(catalog.default || []).length" class="empty">暂无文本表情</p>
      </div>
    </div>

    <div class="emoji-tabs">
      <button type="button" :class="{ active: active === 'dynamic' }" title="动态表情" @click="active = 'dynamic'">
        <svg xmlns="http://www.w3.org/2000/svg" width="26" height="26" fill="none" viewBox="0 0 26 26">
          <circle cx="10.679" cy="15.321" r="8.821" stroke="var(--color-TextPrimary)" stroke-width="1.857"></circle>
          <path fill="var(--color-TextPrimary)" fill-rule="evenodd"
            d="M21.348 15.776A7.893 7.893 0 0 0 10.224 4.652a10.7 10.7 0 0 0-2.972.553 9.74 9.74 0 0 1 8.07-4.276c5.384 0 9.75 4.365 9.75 9.75a9.74 9.74 0 0 1-4.276 8.069c.317-.939.508-1.936.552-2.972"
            clip-rule="evenodd"></path>
          <circle cx="7.893" cy="13.464" r="1.393" fill="var(--color-TextPrimary)"></circle>
          <circle cx="13.464" cy="13.464" r="1.393" fill="var(--color-TextPrimary)"></circle>
          <path fill="var(--color-TextPrimary)"
            d="M14.114 16.714c.41 0 .751.337.66.737a3.6 3.6 0 0 1-1.14 1.89c-.784.696-1.847 1.088-2.955 1.088s-2.171-.392-2.955-1.088a3.6 3.6 0 0 1-1.141-1.89c-.091-.4.25-.737.66-.737h6.871">
          </path>
        </svg>
      </button>
      <button type="button" :class="{ active: active === 'text' }" title="文本表情" @click="active = 'text'">
        <svg xmlns="http://www.w3.org/2000/svg" width="26" height="26" fill="none" viewBox="0 0 26 26">
          <circle cx="13" cy="13" r="10.214" stroke="var(--color-TextPrimary)" stroke-width="1.857"></circle>
          <circle cx="9.75" cy="10.678" r="1.393" fill="var(--color-TextPrimary)"></circle>
          <circle cx="16.25" cy="10.678" r="1.393" fill="var(--color-TextPrimary)"></circle>
          <path fill="var(--color-TextPrimary)"
            d="M16.9 14.393c.41 0 .75.336.67.738a4.06 4.06 0 0 1-1.287 2.217c-.87.783-2.052 1.224-3.283 1.224s-2.412-.44-3.283-1.224A4.06 4.06 0 0 1 8.43 15.13c-.08-.402.26-.738.67-.738h7.8">
          </path>
        </svg>
      </button>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'

defineProps({
  catalog: { type: Object, default: () => ({ default: [], dynamic: [] }) },
})
defineEmits(['select-dynamic', 'select-text'])
const active = ref('dynamic')
</script>

<style scoped>
.emoji-picker {
  width: 360px;
  max-width: 78vw;
  background: var(--vg-bg);
  color: var(--vg-fg);
  border-radius: 10px;
  overflow: hidden;
  box-shadow: var(--vg-shadow-pop);
}

.emoji-body {
  height: min(300px, 46vh);
  min-height: 160px;
  overflow-y: auto;
  padding: 10px;
  background: var(--vg-bg);
}

.emoji-grid {
  display: grid;
  gap: 6px;
}

.dynamic-grid {
  grid-template-columns: repeat(5, minmax(0, 1fr));
}

.text-grid {
  grid-template-columns: repeat(8, minmax(0, 1fr));
}

.emoji-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding: 5px 2px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--vg-fg-2);
  cursor: pointer;
}

.emoji-cell:hover {
  background: var(--vg-bg-hover);
}

.emoji-cell img {
  width: 48px;
  height: 48px;
  object-fit: contain;
}

.text-cell img {
  width: 30px;
  height: 30px;
}

.emoji-cell span {
  width: 100%;
  overflow: hidden;
  font-size: 11px;
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty {
  grid-column: 1 / -1;
  padding: 30px 0;
  color: var(--vg-fg-4);
  font-size: 12px;
  text-align: center;
}

.emoji-tabs {
  display: flex;
  gap: 4px;
  padding: 6px 10px;
  border-top: 1px solid var(--vg-border-soft);
  background: var(--vg-bg-subtle);
}

.emoji-tabs button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 30px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--vg-fg-4);
  cursor: pointer;
}

.emoji-tabs button svg {
  display: block;
  width: 22px;
  height: 22px;
}

.emoji-tabs button.active {
  background: var(--vg-bg-active);
  color: var(--vg-fg);
}
</style>
