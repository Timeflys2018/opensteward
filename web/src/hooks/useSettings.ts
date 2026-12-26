/**
 * 设置面板的数据层。
 *
 * 两个刻意的选择：
 *
 * - **保存后使用服务端返回的结论，不自己在本地拼"已保存"。** 判定可用性要看
 *   凭据解不解得开、开关开没开，那是服务端拿着真实文件才知道的事。
 * - **只提交用户真正改过的字段。** 密钥框留空表示"不改"，把空字符串一起提交
 *   等于每次保存都把密钥抹掉。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

export interface ConnectorField {
  path: string
  kind: string
  label: string
  help: string
  value: string | boolean | null
  is_set: boolean
}

export interface ConnectorCapability {
  name: string
  available: boolean
  reason: string | null
}

export interface ConnectorView {
  id: string
  title: string
  description: string
  status: string
  available: boolean
  unavailable_reason: string | null
  capabilities: ConnectorCapability[]
  cli: string
  doc_path: string
  fields: ConnectorField[]
}

export async function getJson<T>(path: string, token: string | null): Promise<T> {
  const res = await fetch(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    throw new Error(await readApiErrorMessage(res))
  }
  return (await res.json()) as T
}

/** 后端 400/500 的 detail 原样给用户看；非 JSON 响应退回状态码，至少让人知道失败了。 */
export async function readApiErrorMessage(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') return body.detail
  } catch {
    // 非 JSON 响应：退回状态码，至少让用户知道失败了。
  }
  return `请求失败（HTTP ${res.status}）`
}

export function useSettings(token: string | null, active: boolean) {
  const [connectors, setConnectors] = useState<ConnectorView[]>([])
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState<string | null>(null)
  const inflight = useRef(false)

  const reload = useCallback(async () => {
    if (!token || inflight.current) return
    inflight.current = true
    try {
      setConnectors(await getJson<ConnectorView[]>('/api/settings/connectors', token))
      setError(null)
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : '读取设置失败')
    } finally {
      inflight.current = false
    }
  }, [token])

  useEffect(() => {
    if (!active) return
    void reload()
  }, [active, reload])

  const save = useCallback(
    async (connectorId: string, values: Record<string, string | boolean>): Promise<string | null> => {
      if (!token) return '未登录'
      setSaving(connectorId)
      try {
        const res = await fetch(`/api/settings/connectors/${connectorId}`, {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ values }),
        })
        if (!res.ok) {
          const message = await readApiErrorMessage(res)
          setError(message)
          return message
        }
        const updated = (await res.json()) as ConnectorView
        setConnectors((prev) => prev.map((c) => (c.id === updated.id ? updated : c)))
        setError(null)
        return null
      } catch (exc) {
        const message = exc instanceof Error ? exc.message : '保存失败'
        setError(message)
        return message
      } finally {
        setSaving(null)
      }
    },
    [token],
  )

  return { connectors, error, saving, reload, save }
}
