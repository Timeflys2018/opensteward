/**
 * 品牌串与本地存储键的唯一出处。
 *
 * 应用名、代理标签只在这里写一次，其余界面从这里读——否则改名时总有一两处漏掉。
 *
 * localStorage 的键**刻意保留旧值**（`zeyi-theme` / `zeyi-permission-tier`）：
 * 它是用户浏览器里的持久状态，改名会让已登录用户的主题与权限档一夜回到默认。
 * 键名属于存储契约，不属于品牌。`index.html` 里的内联读取无法 import，必须与此处一致。
 */

export const BRAND = {
  appName: 'OpenMuse',
  agentLabel: 'OpenMuse',
  agentEmoji: '🐾',
} as const

export const STORAGE_KEYS = {
  theme: 'zeyi-theme',
  permissionTier: 'zeyi-permission-tier',
} as const

export const agentDisplayName = `${BRAND.agentEmoji} ${BRAND.agentLabel}`
