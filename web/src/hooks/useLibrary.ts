/**
 * Library 的数据层：集合 → 条目 → 预览。
 *
 * 一个刻意的选择：**空集合不是错误。** 还没产生过产物时返回空列表，
 * 界面要说"暂无内容"而不是"加载失败"——把"没发生"和"没采到"混成一句，
 * 这块面板就变成了它想消灭的那种不诚实。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

export interface LibraryCollection {
  id: string
  title: string
  description: string
  present: boolean
  count: number
}

export interface LibraryEntry {
  name: string
  path: string
  kind: 'file' | 'directory'
  size: number
  modified_at: number
}

export interface LibraryPreview {
  text: string | null
  binary: boolean
  truncated: boolean
  size: number
  content_type: string
}

async function getJson<T>(path: string, token: string | null): Promise<T> {
  const res = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
  if (!res.ok) {
    let detail = `请求失败（HTTP ${res.status}）`
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // 非 JSON 响应：保留状态码，至少让用户知道失败了。
    }
    throw new Error(detail)
  }
  return (await res.json()) as T
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export function useLibrary(token: string | null, active: boolean) {
  const [collections, setCollections] = useState<LibraryCollection[]>([])
  const [entries, setEntries] = useState<LibraryEntry[]>([])
  const [truncated, setTruncated] = useState(false)
  const [preview, setPreview] = useState<LibraryPreview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const inflight = useRef(false)

  const loadCollections = useCallback(async () => {
    if (!token) return
    setLoading(true)
    try {
      setCollections(await getJson<LibraryCollection[]>('/api/library/collections', token))
      setError(null)
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : '读取集合失败')
    } finally {
      setLoading(false)
    }
  }, [token])

  const loadEntries = useCallback(
    async (collectionId: string, path = '') => {
      if (!token || inflight.current) return
      inflight.current = true
      setLoading(true)
      try {
        const query = new URLSearchParams(path ? { path } : {})
        const body = await getJson<{ entries: LibraryEntry[]; truncated: boolean }>(
          `/api/library/${collectionId}?${query.toString()}`,
          token,
        )
        setEntries(body.entries)
        setTruncated(body.truncated)
        setPreview(null)
        setError(null)
      } catch (exc) {
        setError(exc instanceof Error ? exc.message : '读取目录失败')
      } finally {
        inflight.current = false
        setLoading(false)
      }
    },
    [token],
  )

  const loadPreview = useCallback(
    async (collectionId: string, path: string) => {
      if (!token) return
      setLoading(true)
      try {
        const query = new URLSearchParams({ path })
        setPreview(
          await getJson<LibraryPreview>(
            `/api/library/${collectionId}/preview?${query.toString()}`,
            token,
          ),
        )
        setError(null)
      } catch (exc) {
        setError(exc instanceof Error ? exc.message : '读取预览失败')
      } finally {
        setLoading(false)
      }
    },
    [token],
  )

  useEffect(() => {
    if (!active) return
    void loadCollections()
  }, [active, loadCollections])

  const downloadUrl = useCallback(
    (collectionId: string, path: string) =>
      `/api/library/${collectionId}/download?${new URLSearchParams({ path }).toString()}`,
    [],
  )

  return {
    collections,
    entries,
    truncated,
    preview,
    error,
    loading,
    loadCollections,
    loadEntries,
    loadPreview,
    downloadUrl,
  }
}
