import { create } from 'zustand'
import type { Theme } from '../types'
import { STORAGE_KEYS } from '../lib/brand'

const THEME_KEY = STORAGE_KEYS.theme

function loadInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'light'
  const stored = window.localStorage.getItem(THEME_KEY)
  return stored === 'dark' ? 'dark' : 'light'
}

function applyThemeToDOM(theme: Theme): void {
  if (typeof document === 'undefined') return
  document.documentElement.setAttribute('data-theme', theme)
  try {
    window.localStorage.setItem(THEME_KEY, theme)
  } catch {
    // Safari private mode rejects setItem; the DOM attribute is already
    // applied so theme works for the current session, just won't persist.
  }
}

interface UiState {
  theme: Theme
  sidebarCollapsed: boolean
}

interface UiActions {
  setTheme: (theme: Theme) => void
  toggleTheme: () => void
  setSidebarCollapsed: (collapsed: boolean) => void
  toggleSidebar: () => void
}

type UiStore = UiState & UiActions

const MOBILE_BREAKPOINT = 768

/**
 * 窄屏默认收起侧栏。
 *
 * 展开态在桌面是 256px 的常驻列；在 375px 的手机上同样占 256px，会把聊天列压到
 * 85px，附件与发送按钮直接跑到视口外（实测 right=590 > 375）。收起态在窄屏是 w-0，
 * 聊天列拿回全部宽度。
 */
function shouldStartCollapsed(): boolean {
  if (typeof window === 'undefined') return false
  return window.innerWidth < MOBILE_BREAKPOINT
}

const initialTheme = loadInitialTheme()
applyThemeToDOM(initialTheme)

export const useUiStore = create<UiStore>((set, get) => ({
  theme: initialTheme,
  sidebarCollapsed: shouldStartCollapsed(),

  setTheme: (theme) => {
    applyThemeToDOM(theme)
    set({ theme })
  },

  toggleTheme: () => {
    const next: Theme = get().theme === 'dark' ? 'light' : 'dark'
    applyThemeToDOM(next)
    set({ theme: next })
  },

  setSidebarCollapsed: (collapsed) => set({ sidebarCollapsed: collapsed }),

  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
}))
