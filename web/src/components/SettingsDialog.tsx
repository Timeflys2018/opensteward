/**
 * 设置对话框：让连接器从"只能手改 JSON"变成"能填的表单"。
 *
 * 三条界面纪律：
 *
 * - **保存后展示探测结论，不展示"保存成功"。** 用户要的是"现在能不能用"。
 *   一句绿色对勾在缺密钥时是假的成功。
 * - **只提交改动过的字段。** 密钥框留空表示不改；把空值一起提交等于每次保存
 *   都抹掉密钥。
 * - **只做四个分栏。** Muse 有十个，但订阅、设备配对、机密 VM、钱包我们没有
 *   对应能力——放一个点进去什么也不能做的控件，比没有入口更糟。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, ChevronRight, Loader2, Settings as SettingsIcon, X } from 'lucide-react'

import { useAuth } from '../context/AuthContext'
import { usePermissionStore, type PermissionTier } from '../stores/permission'
import { useUiStore } from '../stores/ui'
import { useSettings, type ConnectorField, type ConnectorView } from '../hooks/useSettings'
import { BRAND } from '../lib/brand'

interface Props {
  open: boolean
  onClose: () => void
}

type Tab = 'connectors' | 'appearance' | 'permission' | 'about'

const TABS: { id: Tab; label: string }[] = [
  { id: 'connectors', label: '连接器' },
  { id: 'appearance', label: '外观' },
  { id: 'permission', label: '权限档' },
  { id: 'about', label: '关于' },
]

const TIER_LABEL: Record<PermissionTier, string> = {
  'read-only': '只读（不执行写操作）',
  approval: '需批准（写操作前问你）',
  yolo: '放行（不再逐次确认）',
}

const REASON_TEXT: Record<string, string> = {
  'status:planned': '尚未实现',
}

function describeReason(reason: string | null): string {
  if (!reason) return '原因未知'
  if (REASON_TEXT[reason]) return REASON_TEXT[reason]
  const [code, detail] = reason.split(':', 2)
  if (code === 'missing-config') return `缺少配置：${detail}`
  if (code === 'missing-bin') return `缺少可执行文件：${detail}`
  if (code === 'missing-env') return `缺少环境变量：${detail}`
  return reason
}

function FieldInput({
  field,
  value,
  onChange,
}: {
  field: ConnectorField
  value: string | boolean
  onChange: (next: string | boolean) => void
}) {
  if (field.kind === 'bool') {
    return (
      <label className="inline-flex items-center gap-2 cursor-pointer">
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={(e) => onChange(e.target.checked)}
          className="h-4 w-4 rounded border-[var(--c-border)]"
        />
        <span className="text-sm">{field.label}</span>
      </label>
    )
  }

  return (
    <label className="block">
      <span className="block text-xs text-[var(--c-text-secondary)] mb-1">{field.label}</span>
      <input
        type={field.kind === 'secret' ? 'password' : 'text'}
        value={String(value ?? '')}
        placeholder={field.kind === 'secret' && field.is_set ? '已设置（留空不改）' : ''}
        onChange={(e) => onChange(e.target.value)}
        className="w-full px-2 py-1.5 rounded-md bg-[var(--c-bg)] border border-[var(--c-border)]
                   text-sm text-[var(--c-text)] placeholder:text-[var(--c-text-secondary)]
                   focus:outline-none focus:border-[var(--c-accent)]"
      />
    </label>
  )
}

function ConnectorCard({
  connector,
  saving,
  onSave,
}: {
  connector: ConnectorView
  saving: boolean
  onSave: (values: Record<string, string | boolean>) => Promise<string | null>
}) {
  const [expanded, setExpanded] = useState(false)
  const [draft, setDraft] = useState<Record<string, string | boolean>>({})
  const [note, setNote] = useState<string | null>(null)

  const changed = Object.keys(draft).filter((path) => {
    const field = connector.fields.find((f) => f.path === path)
    if (!field) return false
    if (field.kind === 'secret') return String(draft[path] ?? '').trim() !== ''
    return draft[path] !== field.value
  })

  const submit = useCallback(async () => {
    const values: Record<string, string | boolean> = {}
    for (const path of changed) values[path] = draft[path]
    const error = await onSave(values)
    setNote(error ?? null)
    if (!error) setDraft({})
  }, [changed, draft, onSave])

  return (
    <div className="rounded-lg border border-[var(--c-border)] bg-[var(--c-surface)]">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-start justify-between gap-3 p-3 text-left cursor-pointer"
      >
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium">{connector.title}</span>
            <span
              className={`inline-flex items-center gap-1 text-[11px] px-1.5 py-0.5 rounded
                          border border-[var(--c-border)] bg-[var(--c-bg)] text-[var(--c-text)]`}
            >
              <span
                aria-hidden="true"
                className={
                  connector.available
                    ? 'h-1.5 w-1.5 rounded-full bg-[var(--c-success)]'
                    : 'h-1.5 w-1.5 rounded-full border border-[var(--c-warning)]'
                }
              />
              {connector.available ? '可用' : '不可用'}
            </span>
          </div>
          <p className={`mt-1 text-xs text-[var(--c-text-secondary)] ${expanded ? '' : 'truncate'}`}>
            {connector.description}
          </p>
          {!connector.available && (
            <p className="mt-0.5 text-[11px] text-[var(--c-text-secondary)]">
              原因：{describeReason(connector.unavailable_reason)}
            </p>
          )}
        </div>
        <ChevronRight
          size={14}
          aria-hidden="true"
          className={`shrink-0 mt-0.5 text-[var(--c-text-secondary)] transition-transform ${
            expanded ? 'rotate-90' : ''
          }`}
        />
      </button>

      {expanded && (
        <div className="px-3 pb-3 space-y-3">
          {connector.fields.length === 0 && (
            <p className="text-xs text-[var(--c-text-secondary)]">这个连接器没有可配置项。</p>
          )}
          {connector.fields.map((field) => (
            <div key={field.path}>
              <FieldInput
                field={field}
                value={draft[field.path] ?? (field.kind === 'bool' ? Boolean(field.value) : '')}
                onChange={(next) => setDraft((prev) => ({ ...prev, [field.path]: next }))}
              />
              {field.help && (
                <p className="mt-1 text-[11px] text-[var(--c-text-secondary)]">{field.help}</p>
              )}
            </div>
          ))}

          {connector.capabilities.length > 0 && (
            <div className="pt-1">
              <p className="text-xs text-[var(--c-text-secondary)] mb-1">能做什么</p>
              <ul className="space-y-0.5">
                {connector.capabilities.map((cap) => (
                  <li key={cap.name} className="text-xs flex items-start gap-1.5">
                    <span
                      className={
                        cap.available
                          ? 'text-[var(--c-success)]'
                          : 'text-[var(--c-text-secondary)]'
                      }
                    >
                      {cap.available ? '●' : '○'}
                    </span>
                    <span className={cap.available ? '' : 'text-[var(--c-text-secondary)]'}>
                      {cap.name}
                      {!cap.available && cap.reason ? `（${describeReason(cap.reason)}）` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              onClick={() => void submit()}
              disabled={saving || changed.length === 0}
              className="px-3 py-1.5 rounded-md text-xs cursor-pointer
                         bg-[var(--c-accent)] text-white
                         disabled:bg-[var(--c-bg)] disabled:text-[var(--c-text-secondary)]
                         disabled:border disabled:border-[var(--c-border)]
                         disabled:cursor-not-allowed"
            >
              {saving ? '保存中…' : '保存'}
            </button>
            {changed.length === 0 && (
              <span className="text-[11px] text-[var(--c-text-secondary)]">没有改动</span>
            )}
            {note && <span className="text-[11px] text-[var(--c-error)]">{note}</span>}
          </div>
        </div>
      )}
    </div>
  )
}

export default function SettingsDialog({ open, onClose }: Props) {
  const { token } = useAuth()
  const [tab, setTab] = useState<Tab>('connectors')
  const dialogRef = useRef<HTMLDivElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const theme = useUiStore((s) => s.theme)
  const setTheme = useUiStore((s) => s.setTheme)
  const tier = usePermissionStore((s) => s.tier)
  const setTier = usePermissionStore((s) => s.setTier)
  const { connectors, error, saving, save } = useSettings(token, open)

  useEffect(() => {
    if (!open) return
    returnFocusRef.current = document.activeElement as HTMLElement | null
    dialogRef.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      returnFocusRef.current?.focus()
    }
  }, [open, onClose])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-label="设置">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-[2px]" onClick={onClose} />
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="relative w-full max-w-2xl max-h-[85vh] flex flex-col rounded-xl
                   bg-[var(--c-surface)] border border-[var(--c-border)] shadow-xl outline-none"
      >
        <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--c-border)]">
          <div className="flex items-center gap-2 text-sm font-medium">
            <SettingsIcon size={16} />
            <span>设置</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭设置"
            className="p-1.5 rounded-md hover:bg-[var(--c-bg)] text-[var(--c-text-secondary)] cursor-pointer"
          >
            <X size={16} />
          </button>
        </div>

        <div className="flex gap-1 px-3 pt-2 border-b border-[var(--c-border)]">
          {TABS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              aria-selected={tab === item.id}
              className={`px-3 py-1.5 text-xs rounded-t-md cursor-pointer border-b-2 ${
                tab === item.id
                  ? 'bg-[var(--c-bg)] text-[var(--c-text)] font-medium border-[var(--c-accent)]'
                  : 'text-[var(--c-text-secondary)] hover:text-[var(--c-text)] border-transparent'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-2 pb-6">
          {tab === 'connectors' && (
            <>
              {!token && (
                <p className="text-xs text-[var(--c-text-secondary)]">登录后才能配置连接器。</p>
              )}
              {error && <p className="text-xs text-[var(--c-error)]">{error}</p>}
              {connectors.map((connector) => (
                <ConnectorCard
                  key={connector.id}
                  connector={connector}
                  saving={saving === connector.id}
                  onSave={(values) => save(connector.id, values)}
                />
              ))}
              {token && connectors.length === 0 && !error && (
                <p className="text-xs text-[var(--c-text-secondary)]">还没有登记任何连接器。</p>
              )}
            </>
          )}

          {tab === 'appearance' && (
            <div className="space-y-2">
              {(['light', 'dark'] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setTheme(option)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-lg
                             border border-[var(--c-border)] text-sm cursor-pointer
                             hover:bg-[var(--c-bg)]"
                >
                  <span>{option === 'light' ? '浅色' : '深色'}</span>
                  {theme === option && <Check size={14} className="text-[var(--c-accent)]" />}
                </button>
              ))}
            </div>
          )}

          {tab === 'permission' && (
            <div className="space-y-2">
              {(Object.keys(TIER_LABEL) as PermissionTier[]).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setTier(option)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-lg
                             border border-[var(--c-border)] text-sm cursor-pointer
                             hover:bg-[var(--c-bg)]"
                >
                  <span>{TIER_LABEL[option]}</span>
                  {tier === option && <Check size={14} className="text-[var(--c-accent)]" />}
                </button>
              ))}
              <p className="text-[11px] text-[var(--c-text-secondary)] pt-1">
                「放行」之后写操作不再逐次确认，包括删除文件与提交变更。
              </p>
            </div>
          )}

          {tab === 'about' && (
            <div className="space-y-2 text-sm">
              <p>
                {BRAND.agentEmoji} {BRAND.agentLabel}：一个会长期记住你、能定时替你盯事、
                能替你上网办事的个人助理。
              </p>
              <p className="text-xs text-[var(--c-text-secondary)]">
                数据都在本机数据目录里；密钥单独存放，不写进主配置。
              </p>
            </div>
          )}
        </div>

        {saving && (
          <div className="px-4 py-2 border-t border-[var(--c-border)] text-xs text-[var(--c-text-secondary)] flex items-center gap-2">
            <Loader2 size={12} className="animate-spin" />
            <span>正在保存并重新探测</span>
          </div>
        )}
      </div>
    </div>
  )
}
