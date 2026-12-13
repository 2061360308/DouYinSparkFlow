// 构建期平台开关：桌面 app 与 Docker/web 控制台共用同一套 Vue 代码。
// Vite 会在打包时静态替换 import.meta.env.VITE_APP_MODE，未定义时默认 desktop。
export const APP_MODE = import.meta.env.VITE_APP_MODE || 'desktop'
export const IS_WEB = APP_MODE === 'web'
export const IS_DESKTOP = !IS_WEB
