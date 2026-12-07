/**
 * 消息全文检索：给 `Cmd+K` 补上"按内容找"。
 *
 * 两个刻意的选择：
 *
 * - **防抖 200ms。** 每敲一个字都发请求，在中文输入下等于每个拼音都查一次。
 * - **失败清空而不是报错。** 搜索框旁边的红字只会让人以为产品坏了；
 *   搜不到就是没有。
 */
import { useEffect, useRef, useState } from 'react'

import type { MessageHit } from '../components/CommandPalette'

const DEBOUNCE_MS = 200

export interface MessageSearchState {
  hits: MessageHit[]
  /** 索引还在补齐：此时"搜不到"不等于"没有"。 */
  pending: boolean
}

export function useMessageSearch(
  token: string | null,
  query: string,
  active: boolean,
): MessageSearchState {
  const [hits, setHits] = useState<MessageHit[]>([])
  const [pending, setPending] = useState(false)
  const seq = useRef(0)

  useEffect(() => {
    if (!active || !token || query.trim().length < 1) {
      // 必须 bump：否则在途请求返回后仍会 setHits，清空输入却冒出旧结果。
      seq.current++
      setHits([])
      setPending(false)
      return
    }
    const id = ++seq.current
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const params = new URLSearchParams({ q: query })
          const res = await fetch(`/api/search?${params.toString()}`, {
            headers: { Authorization: `Bearer ${token}` },
          })
          if (!res.ok) {
            if (id === seq.current) setHits([])
            return
          }
          const body = (await res.json()) as {
            hits: MessageHit[]
            indexing_pending?: boolean
          }
          if (id === seq.current) {
            setHits(body.hits)
            setPending(Boolean(body.indexing_pending))
          }
        } catch {
          if (id === seq.current) setHits([])
        }
      })()
    }, DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [active, query, token])

  return { hits, pending }
}
