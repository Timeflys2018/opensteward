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
  const listSeq = useRef(0)
  const previewSeq = useRef(0)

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
      if (!token) return
      // 序号而不是"有请求在飞就丢弃"：丢弃会让快速切换时显示上一个集合的文件。
      const seq = ++listSeq.current
      setLoading(true)
      try {
        const query = new URLSearchParams(path ? { path } : {})
        const body = await getJson<{ entries: LibraryEntry[]; truncated: boolean }>(
          `/api/library/${collectionId}?${query.toString()}`,
          token,
        )
        if (seq !== listSeq.current) return
        setEntries(body.entries)
        setTruncated(body.truncated)
        previewSeq.current += 1
        setPreview(null)
        setError(null)
      } catch (exc) {
        if (seq !== listSeq.current) return
        setError(exc instanceof Error ? exc.message : '读取目录失败')
      } finally {
        if (seq === listSeq.current) setLoading(false)
      }
    },
    [token],
  )

  const loadPreview = useCallback(
    async (collectionId: string, path: string) => {
      if (!token) return
      // 快速点两个文件时，先发的慢请求会后返回并覆盖预览——序号让过期响应作废。
      const seq = ++previewSeq.current
      setLoading(true)
      try {
        const query = new URLSearchParams({ path })
        const body = await getJson<LibraryPreview>(
          `/api/library/${collectionId}/preview?${query.toString()}`,
          token,
        )
        if (seq !== previewSeq.current) return
        setPreview(body)
        setError(null)
      } catch (exc) {
        if (seq !== previewSeq.current) return
        setPreview(null)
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

  const download = useCallback(
    async (collectionId: string, path: string, name: string) => {
      if (!token) return
      // 不能直接用 <a href>：鉴权走 Authorization 头，裸链接带不上，浏览器里必然 401。
      try {
        const res = await fetch(
          `/api/library/${collectionId}/download?${new URLSearchParams({ path }).toString()}`,
          { headers: { Authorization: `Bearer ${token}` } },
        )
        if (!res.ok) {
          setError(`下载失败（HTTP ${res.status}）`)
          return
        }
        const blob = await res.blob()
        const href = URL.createObjectURL(blob)
        const anchor = document.createElement('a')
        anchor.href = href
        anchor.download = name
        anchor.click()
        URL.revokeObjectURL(href)
      } catch (exc) {
        setError(exc instanceof Error ? exc.message : '下载失败')
      }
    },
    [token],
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
    download,
  }
}
