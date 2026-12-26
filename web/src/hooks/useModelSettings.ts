/**
 * 「设置 → 模型」的数据层。
 *
 * 和连接器同一条纪律：保存后展示服务端给出的「现在能不能用」，不在本地拼一句
 * 「已保存」；密钥只在用户真的填了值时才提交，留空表示不改。
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import { getJson, readApiErrorMessage } from './useSettings'

export interface ModelView {
  provider: string
  base_url: string | null
  default_model: string
  models: string[]
  api_key_set: boolean
  ready: boolean
  missing_reason: string | null
}

export interface ModelPatch {
  api_key?: string
  base_url?: string
  default_model?: string
  models?: string[]
}

export function useModelSettings(token: string | null, active: boolean) {
  const [model, setModel] = useState<ModelView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const inflight = useRef(false)

  const reload = useCallback(async () => {
    if (!token || inflight.current) return
    inflight.current = true
    try {
      setModel(await getJson<ModelView>('/api/settings/model', token))
      setError(null)
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : '读取模型配置失败')
    } finally {
      inflight.current = false
    }
  }, [token])

  useEffect(() => {
    if (!active) return
    void reload()
  }, [active, reload])

  const save = useCallback(
    async (patch: ModelPatch): Promise<string | null> => {
      if (!token) return '未登录'
      setSaving(true)
      try {
        const res = await fetch('/api/settings/model', {
          method: 'POST',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify(patch),
        })
        if (!res.ok) {
          const message = await readApiErrorMessage(res)
          setError(message)
          return message
        }
        setModel((await res.json()) as ModelView)
        setError(null)
        return null
      } catch (exc) {
        const message = exc instanceof Error ? exc.message : '保存失败'
        setError(message)
        return message
      } finally {
        setSaving(false)
      }
    },
    [token],
  )

  return { model, error, saving, reload, save }
}
