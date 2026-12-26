import { useEffect, useState, type FormEvent } from 'react'
import { useAuth } from '../context/AuthContext'
import { ArrowRight, Loader2 } from 'lucide-react'
import { BRAND } from '../lib/brand'
import type { SetupStatusResponse } from '../types'

type Mode = 'checking' | 'login' | 'setup'

const INPUT_CLASS = `w-full h-11 px-3.5 rounded-lg bg-[var(--c-surface)] border border-[var(--c-border)]
  text-[var(--c-text)] placeholder:text-[var(--c-text-secondary)]/50
  focus:outline-none focus:ring-2 focus:ring-[var(--c-accent)]/40 focus:border-[var(--c-accent)]
  transition-all text-sm`

const SUBMIT_CLASS = `w-full h-11 rounded-lg bg-[var(--c-accent)] text-white font-medium text-sm
  flex items-center justify-center gap-2
  hover:brightness-110 active:scale-[0.98]
  disabled:opacity-40 disabled:pointer-events-none
  transition-all duration-150 cursor-pointer`

const LINK_CLASS = `text-[var(--c-text-secondary)] hover:text-[var(--c-text)]
  underline underline-offset-2 cursor-pointer`

export default function Login() {
  const { login, loginError, loading } = useAuth()
  const [mode, setMode] = useState<Mode>('checking')
  const [needsSetup, setNeedsSetup] = useState(false)
  const [uid, setUid] = useState('')
  const [pwd, setPwd] = useState('')
  const [confirm, setConfirm] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [submittingSetup, setSubmittingSetup] = useState(false)

  // 首次启动时（还没有人自己设过账号）显示「创建管理员账号」；其余情况是普通登录。
  useEffect(() => {
    let cancelled = false
    fetch('/api/auth/setup')
      .then((res) => (res.ok ? (res.json() as Promise<SetupStatusResponse>) : null))
      .then((data) => {
        if (cancelled) return
        if (data?.needs_setup) {
          setNeedsSetup(true)
          setMode('setup')
          setUid('admin')
        } else {
          setMode('login')
        }
      })
      .catch(() => {
        // 旧后端没有这个接口时退化成普通登录。
        if (!cancelled) setMode('login')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (uid.trim()) login(uid.trim(), pwd)
  }

  const submitSetup = async (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    const name = uid.trim()
    if (!name) {
      setFormError('请输入用户名')
      return
    }
    if (pwd.length < 8) {
      setFormError('密码至少需要 8 个字符')
      return
    }
    if (pwd !== confirm) {
      setFormError('两次输入的密码不一致')
      return
    }
    setSubmittingSetup(true)
    try {
      const res = await fetch('/api/auth/setup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: name, password: pwd }),
      })
      if (!res.ok) {
        if (res.status === 409) {
          // 别处已经设置过账号了：切回登录，别让用户对着一个永远失败的表格。
          setNeedsSetup(false)
          setMode('login')
          setFormError('管理员账号已经设置过了，请直接登录')
          return
        }
        let detail = ''
        try {
          const body = await res.json()
          if (typeof body?.detail === 'string') detail = body.detail
        } catch {
          // 响应体不是 JSON 时用状态码兜底
        }
        setFormError(detail || `创建账号失败（HTTP ${res.status}）`)
        return
      }
      await login(name, pwd)
    } catch {
      setFormError('无法连接服务，请稍后再试')
    } finally {
      setSubmittingSetup(false)
    }
  }

  if (mode === 'checking') {
    return (
      <div className="min-h-screen grid place-items-center bg-[var(--c-bg)]">
        <Loader2 size={20} className="animate-spin text-[var(--c-text-secondary)]" />
      </div>
    )
  }

  const isSetup = mode === 'setup'
  const shownError = formError ?? loginError
  const busy = loading || submittingSetup

  return (
    <div className="min-h-screen grid place-items-center bg-[var(--c-bg)] px-4">
      <form onSubmit={isSetup ? submitSetup : submit} className="w-full max-w-sm space-y-6">
        <div className="flex items-center gap-3 mb-2">
          <div className="p-2.5 rounded-xl bg-[var(--c-accent)] text-white">
            <span className="text-[22px] leading-none">{BRAND.agentEmoji}</span>
          </div>
          <h1 className="text-2xl font-display font-semibold tracking-tight text-[var(--c-text)]">
            {BRAND.appName}
          </h1>
        </div>

        <p className="text-sm text-[var(--c-text-secondary)] leading-relaxed">
          {isSetup
            ? 'Create the admin account for this workspace.'
            : 'Sign in to your personal agent workspace.'}
        </p>

        {shownError && (
          <div className="px-3 py-2 rounded-lg bg-[var(--c-error)]/10 text-[var(--c-error)] text-sm border border-[var(--c-error)]/20">
            {shownError}
          </div>
        )}

        <div className="space-y-3">
          <input
            type="text"
            placeholder={isSetup ? 'Username' : 'User ID'}
            value={uid}
            onChange={(e) => setUid(e.target.value)}
            autoComplete="username"
            autoFocus
            className={INPUT_CLASS}
          />
          <input
            type="password"
            placeholder="Password"
            value={pwd}
            onChange={(e) => setPwd(e.target.value)}
            autoComplete={isSetup ? 'new-password' : 'current-password'}
            className={INPUT_CLASS}
          />
          {isSetup && (
            <input
              type="password"
              placeholder="Confirm password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              className={INPUT_CLASS}
            />
          )}
        </div>

        <button type="submit" disabled={busy || !uid.trim()} className={SUBMIT_CLASS}>
          {busy ? (
            <Loader2 size={16} className="animate-spin" />
          ) : (
            <>
              {isSetup ? 'Create and sign in' : 'Sign in'}
              <ArrowRight size={15} />
            </>
          )}
        </button>

        <div className="text-center text-xs space-y-2">
          {isSetup ? (
            <button
              type="button"
              className={LINK_CLASS}
              onClick={() => {
                setFormError(null)
                setMode('login')
                setUid('')
              }}
            >
              Already have an account? Sign in
            </button>
          ) : needsSetup ? (
            <button
              type="button"
              className={LINK_CLASS}
              onClick={() => {
                setFormError(null)
                setMode('setup')
                setUid('admin')
              }}
            >
              First time here? Create admin account
            </button>
          ) : null}
          {!isSetup && (
            <p className="text-[var(--c-text-secondary)] leading-relaxed">
              忘记口令？在终端运行{' '}
              <code className="px-1 py-0.5 rounded bg-[var(--c-bg)] border border-[var(--c-border)]">
                opensteward credentials set --user {uid.trim() || 'admin'}
              </code>{' '}
              重置。
            </p>
          )}
        </div>
      </form>
    </div>
  )
}
