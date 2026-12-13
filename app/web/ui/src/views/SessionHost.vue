<template>
  <BrowserSession
    v-if="store.active"
    :session="store.active"
    @saved-login="$emit('saved-login', $event)"
    @conversations-saved="$emit('conversations-saved', $event)"
    @close="clearActiveSession"
  />
  <BrowserWindow
    v-if="IS_WEB && store.active && store.active.kind === 'login'"
    :session="store.active"
  />
</template>

<script setup>
import BrowserSession from './BrowserSession.vue'
import BrowserWindow from './BrowserWindow.vue'
import { sessionStore as store, clearActiveSession } from '../sessionStore'
import { IS_WEB } from '../platform'

defineEmits(['saved-login', 'conversations-saved'])
</script>
