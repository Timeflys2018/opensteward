import {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
  type ReactNode,
} from 'react'
import type { AuthTokenResponse } from '../types'
import { STORAGE_KEYS } from '../lib/brand'

/** 内存里不存 token 之外的登录态；刷新要靠 sessionStorage 恢复，否则一刷就回登录页。 */
function readStored(field: string): string | null {
  try {
    return window.sessionStorage.getItem(field)
  } catch {
    return null
  }
}

function writeStored(field: string, value: string | null): void {
  try {
    if (value === null) window.sessionStorage.removeItem(field)
    else window.sessionStorage.setItem(field, value)
  } catch {
    // 隐私模式下 sessionStorage 可能抛异常；退化为"刷新需重新登录"，不阻断登录本身。
  }
}

interface AuthState {
  token: string | null
  userId: string | null
  isAdmin: boolean
  login: (userId: string, password: string) => Promise<void>
  logout: () => void
  loginError: string | null
  loading: boolean
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => readStored(STORAGE_KEYS.authToken))
  const [userId, setUserId] = useState<string | null>(() => readStored(STORAGE_KEYS.authUserId))
  const [isAdmin, setIsAdmin] = useState(false)
  const [loginError, setLoginError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  // 恢复出来的 token 也要还原 isAdmin，否则管理员按钮在刷新后消失。
  useEffect(() => {
    if (!token) {
      setIsAdmin(false)
      return
    }
    try {
      const payload = JSON.parse(atob(token.split('.')[1]))
      setIsAdmin(payload.admin === true || payload.role === 'admin')
    } catch {
      setIsAdmin(false)
    }
  }, [token])

  const login = useCallback(async (uid: string, password: string) => {
    setLoading(true)
    setLoginError(null)
    try {
      const res = await fetch('/api/auth/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: uid, password }),
      })
      if (!res.ok) {
        // 不能把响应体原样抛给用户：那是 `{"detail":"Invalid credentials"}` 这种
        // 后端内部串，界面上看起来像程序坏了。按状态码给一句人话。
        if (res.status === 401) throw new Error('用户名或密码不正确')
        if (res.status === 429) throw new Error('尝试过于频繁，稍后再试')
        throw new Error(`登录失败（HTTP ${res.status}）`)
      }
      const data: AuthTokenResponse = await res.json()
      writeStored(STORAGE_KEYS.authToken, data.token)
      writeStored(STORAGE_KEYS.authUserId, uid)
      setToken(data.token)
      setUserId(uid)

      try {
        const payload = JSON.parse(atob(data.token.split('.')[1]))
        setIsAdmin(payload.admin === true || payload.role === 'admin')
      } catch {
        setIsAdmin(false)
      }
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : 'Login failed')
    } finally {
      setLoading(false)
    }
  }, [])

  const logout = useCallback(() => {
    writeStored(STORAGE_KEYS.authToken, null)
    writeStored(STORAGE_KEYS.authUserId, null)
    setToken(null)
    setUserId(null)
    setIsAdmin(false)
  }, [])

  return (
    <AuthContext.Provider
      value={{ token, userId, isAdmin, login, logout, loginError, loading }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be inside AuthProvider')
  return ctx
}
