import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// PWA：只在生产构建里注册。开发环境注册 SW 会让热更新拿到缓存里的旧模块，
// 表现成"改了代码没反应"，排查成本极高。
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch((err: unknown) => {
      // 注册失败不该影响主流程：应用照常可用，只是不能安装、不能离线打开。
      console.warn('[pwa] service worker 注册失败', err)
    })
  })
}
