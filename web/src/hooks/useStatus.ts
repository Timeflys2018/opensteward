/**
 * 状态面板的数据层。
 *
 * 三件事刻意这样定：
 *
 * - **轮询而不是推送**：调度器只有内存里的唤醒事件，不外发状态变更。15 秒是
 *   "用户点开面板时基本是新的"与"别把后端当数据库打"之间的折中。
 * - **页面隐藏时不轮询**，回来立即拉一次。后台标签页每 15 秒发一次请求，
 *   换来的只是没人看的数据。
 * - **写之后立即重取**，不等下一个轮询窗口。否则用户删完任务还会看到它，
 *   然后点第二次——第二次就是一条错误。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

export interface StatusJob {
  id: string
  prompt: string
  schedule: string
  timezone: string
  status: string
  deliver_to: string
  next_due_at: string | null
  last_run_status: string | null
  last_run_summary: string | null
  unresolved: number
}

export interface StatusRun {
  id: string
  started_at: string
  finished_at: string | null
  status: string
  summary: string
  error: string | null
}

export interface StatusJobDetail extends StatusJob {
  runs: StatusRun[]
  preauth: { tool: string; target: string }[]
}

export interface TimelineItem {
  kind: 'run' | 'notification' | 'approval'
  at: string
  title: string
  detail: string
  status: string
  job_id: string | null
}

export interface CollectorState {
  installed: boolean
  level_ok: boolean
  last_row_at: string | null
  web_rows: number
  non_web_rows: number
  dropped: number
}

export interface StatusActivity {
  items: TimelineItem[]
  collector: CollectorState
  scope: string
}

export interface StatusDenial {
  id: string
  run_id: string
  tool: string
  target: string
  description: string
  approvable: boolean
}

export interface PendingApproval {
  job_id: string
  prompt: string
  deliver_to: string
  denials: StatusDenial[]
  preauth: { tool: string; target: string }[]
}

export type PanelTab = 'activity' | 'approvals' | 'upcoming' | 'identity'

interface StatusState {
  jobs: StatusJob[]
  activity: StatusActivity | null
  approvals: PendingApproval[]
  detail: StatusJobDetail | null
  detailId: string | null
  error: string | null
  loading: boolean
  /** 已接受的批准：用来区分"触发了但没跑起来"与"还在跑"。 */
  acceptedAt: string | null
  acceptedJobId: string | null
}

const POLL_MS = 15_000

async function getJson<T>(path: string, token: string | null): Promise<T> {
  const res = await fetch(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    throw new Error(res.status === 401 ? '登录已过期，请重新登录' : `请求失败（${res.status}）`)
  }
  return (await res.json()) as T
}

export function useStatus(token: string | null, active: boolean) {
  const [state, setState] = useState<StatusState>({
    jobs: [],
    activity: null,
    approvals: [],
    detail: null,
    detailId: null,
    error: null,
    loading: false,
    acceptedAt: null,
    acceptedJobId: null,
  })
  const inflight = useRef(false)

  const refresh = useCallback(async () => {
    if (!token || inflight.current) return
    inflight.current = true
    setState((s) => ({ ...s, loading: true }))
    try {
      const [jobs, activity, approvals] = await Promise.all([
        getJson<StatusJob[]>('/api/status/jobs', token),
        getJson<StatusActivity>('/api/status/activity', token),
        getJson<PendingApproval[]>('/api/status/approvals', token),
      ])
      setState((s) => ({ ...s, jobs, activity, approvals, error: null, loading: false }))
    } catch (err) {
      setState((s) => ({
        ...s,
        error: err instanceof Error ? err.message : '加载失败',
        loading: false,
      }))
    } finally {
      inflight.current = false
    }
  }, [token])

  const openDetail = useCallback(
    async (jobId: string) => {
      if (!token) return
      setState((s) => ({ ...s, detailId: jobId }))
      try {
        const detail = await getJson<StatusJobDetail>(`/api/status/jobs/${jobId}`, token)
        setState((s) => ({ ...s, detail }))
      } catch (err) {
        setState((s) => ({
          ...s,
          error: err instanceof Error ? err.message : '加载失败',
        }))
      }
    },
    [token],
  )

  const closeDetail = useCallback(() => {
    setState((s) => ({ ...s, detail: null, detailId: null }))
  }, [])

  const post = useCallback(
    async (path: string): Promise<{ ok: boolean; status: number; detail?: string }> => {
      const res = await fetch(path, {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      let detail: string | undefined
      if (res.status !== 204) {
        try {
          const body = await res.json()
          detail = typeof body?.detail === 'string' ? body.detail : undefined
        } catch {
          // 204 与非 JSON 错误体都不该让调用方崩。
        }
      }
      return { ok: res.ok, status: res.status, detail }
    },
    [token],
  )

  const mutate = useCallback(
    async (path: string) => {
      const result = await post(path)
      // 写完立即重取：等 15 秒会让用户看到"删了还在"并点第二次。
      await refresh()
      if (state.detailId) await openDetail(state.detailId)
      return result
    },
    [post, refresh, openDetail, state.detailId],
  )

  const approve = useCallback(
    async (denialId: string) => {
      const result = await mutate(`/api/status/approvals/${denialId}/approve`)
      if (result.ok) {
        setState((s) => ({
          ...s,
          acceptedAt: new Date().toISOString(),
          acceptedJobId: state.detailId ?? null,
        }))
      }
      return result
    },
    [mutate, state.detailId],
  )

  useEffect(() => {
    if (!active) return
    void refresh()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void refresh()
    }, POLL_MS)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void refresh()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [active, refresh])

  return {
    ...state,
    refresh,
    openDetail,
    closeDetail,
    pause: (id: string) => mutate(`/api/status/jobs/${id}/pause`),
    resume: (id: string) => mutate(`/api/status/jobs/${id}/resume`),
    remove: (id: string) => mutate(`/api/status/jobs/${id}/delete`),
    approve,
    deny: (id: string) => mutate(`/api/status/approvals/${id}/deny`),
  }
}

/** 估算时间：只给相对量，绝对值放 `title`。 */
export function describeDue(raw: string | null): string {
  if (!raw) return '未排期'
  const when = new Date(raw)
  if (Number.isNaN(when.getTime())) return '未排期'
  const diffMs = when.getTime() - Date.now()
  if (diffMs <= 0) return '即将运行'
  const minutes = Math.round(diffMs / 60_000)
  if (minutes < 60) return `约 ${minutes} 分钟后`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `约 ${hours} 小时后`
  return `约 ${Math.round(hours / 24)} 天后`
}
