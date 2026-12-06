/**
 * 状态面板：用户自己核实"后台做了什么"的地方。
 *
 * 三条界面纪律，都是从"面板会不会骗人"倒推出来的：
 *
 * - **Activity 抬头写明覆盖范围**。它记录的是后台运行、通知投递与网页前台的审批判定，
 *   不是模型的推理过程。不写，用户会以为看到的是全部。
 * - **采集失败与"没发生"必须分开显示**。空列表有两种含义：真的没有，和根本没采到。
 *   把它们合并成一句"还没有记录"，这块面板就变成了它想消灭的那种不诚实。
 * - **预授权清单可见**。批准是**永久**放行，点几次之后事实上的范围比用户以为的大；
 *   只展示"这次被拒了什么"会让他看不见累积。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  Check,
  ChevronRight,
  Pause,
  Play,
  RefreshCw,
  ShieldQuestion,
  Trash2,
  UserRound,
  X,
} from 'lucide-react'

import { describeDue, useStatus, type PanelTab } from '../hooks/useStatus'
import MarkdownRenderer from './MarkdownRenderer'
import { useAuth } from '../context/AuthContext'
import { BRAND } from '../lib/brand'

interface Props {
  open: boolean
  onClose: () => void
  /** 打开时默认落在哪个分页。 */
  initialTab?: PanelTab
  /** 面板里点"聊这个"时把一句话塞进输入框。 */
  onDraftMessage?: (text: string) => void
}

const TABS: { id: PanelTab; label: string }[] = [
  { id: 'activity', label: 'Activity' },
  { id: 'approvals', label: 'Approvals' },
  { id: 'upcoming', label: 'Upcoming' },
  { id: 'identity', label: 'Identity' },
]

const STATUS_LABEL: Record<string, string> = {
  running: '执行中',
  ok: '完成',
  failed: '失败',
  needs_approval: '需要你批准',
  missed: '已错过',
  // `active` 是"会按调度继续跑"，不是"此刻正在跑"。写成"运行中"会让用户以为
  // 有个东西正在进行——这块面板最不该犯的就是这种误读。
  active: '已启用',
  paused: '已暂停',
  done: '已完成',
}

function label(status: string): string {
  return STATUS_LABEL[status] ?? status
}

export default function StatusPanel({ open, onClose, initialTab = 'activity', onDraftMessage }: Props) {
  const { token } = useAuth()
  const [tab, setTab] = useState<PanelTab>(initialTab)
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const status = useStatus(token, open)

  useEffect(() => {
    if (open) setTab(initialTab)
  }, [open, initialTab])

  useEffect(() => {
    if (!open) return
    closeRef.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      // 站点里已有若干各自挂 window 的 Esc 监听；这里让位给已经处理过的那一层，
      // 否则面板里嵌的删除确认会被一次 Esc 同时关掉两层。
      if (event.defaultPrevented) return
      onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  const askToDelete = useCallback((jobId: string) => {
    setConfirmDelete(jobId)
  }, [])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-label="状态面板">
      <button
        type="button"
        aria-label="关闭面板"
        onClick={onClose}
        className="flex-1 bg-black/40 cursor-default"
      />
      <aside className="w-full max-w-md h-full bg-[var(--c-bg)] border-l border-[var(--c-border)] flex flex-col shadow-2xl">
        <header className="flex items-center justify-between px-4 h-13 shrink-0 border-b border-[var(--c-border)]">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Activity size={16} className="text-[var(--c-text-secondary)]" />
            <span>状态</span>
            {status.loading && (
              <RefreshCw size={12} className="animate-spin text-[var(--c-text-secondary)]" />
            )}
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="p-2 rounded-lg hover:bg-[var(--c-surface)] text-[var(--c-text-secondary)] cursor-pointer"
          >
            <X size={16} />
          </button>
        </header>

        <nav className="flex shrink-0 border-b border-[var(--c-border)]">
          {TABS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              aria-current={tab === item.id}
              className={`flex-1 py-2.5 text-xs font-medium cursor-pointer transition-colors ${
                tab === item.id
                  ? 'text-[var(--c-accent)] border-b-2 border-[var(--c-accent)] -mb-px'
                  : 'text-[var(--c-text-secondary)] hover:text-[var(--c-text)]'
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="flex-1 overflow-y-auto px-4 py-4 space-y-3">
          {status.error && (
            <p className="text-xs text-[var(--c-error)] border border-[var(--c-error)]/40 rounded-lg px-3 py-2">
              {status.error}
            </p>
          )}
          {tab === 'activity' && <ActivityTab status={status} />}
          {tab === 'approvals' && (
            <ApprovalsTab status={status} onDraftMessage={onDraftMessage} />
          )}
          {tab === 'upcoming' && (
            <UpcomingTab
              status={status}
              confirmDelete={confirmDelete}
              onAskDelete={askToDelete}
              onCancelDelete={() => setConfirmDelete(null)}
            />
          )}
          {tab === 'identity' && <IdentityTab onDraftMessage={onDraftMessage} />}
        </div>
      </aside>
    </div>
  )
}

type StatusApi = ReturnType<typeof useStatus>

function Empty({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-xs text-[var(--c-text-secondary)] px-1 py-6 text-center leading-relaxed">
      {children}
    </p>
  )
}

function ActivityTab({ status }: { status: StatusApi }) {
  const collector = status.activity?.collector
  const items = status.activity?.items ?? []

  // 三种情况必须分开：没采到、采到了但本实例没有网页判定、这段时间没有事件。
  const notCollecting = collector && (!collector.installed || !collector.level_ok)
  const noWebRows = collector && collector.installed && collector.level_ok && !collector.last_row_at

  return (
    <div className="space-y-3">
      <p className="text-[11px] text-[var(--c-text-secondary)] leading-relaxed border-l-2 border-[var(--c-border)] pl-2">
        {status.activity?.scope ??
          '这里记录的是后台运行、通知投递与网页前台的审批判定；模型的推理过程不在这里。'}
      </p>

      {notCollecting && (
        <div className="rounded-lg border border-[var(--c-warning)]/40 bg-[var(--c-warning)]/5 px-3 py-2">
          <p className="text-xs text-[var(--c-text)] font-medium">审批判定采集未生效</p>
          <p className="text-[11px] text-[var(--c-text-secondary)] mt-1 leading-relaxed">
            {collector?.installed
              ? '日志级别高于 INFO，判定行不会被记录。'
              : '监听未安装。' }
            下面的列表只有运行与通知，不含前台判定。
          </p>
        </div>
      )}

      {noWebRows && (
        <p className="text-[11px] text-[var(--c-text-secondary)] px-1">
          采集正常，但本实例还没有网页前台的审批判定。
          {collector && collector.non_web_rows > 0 && `（另有 ${collector.non_web_rows} 条非网页渠道的判定未在此展示）`}
        </p>
      )}

      {items.length === 0 && !notCollecting && !noWebRows && (
        <Empty>这段时间没有后台运行记录。</Empty>
      )}

      {items.map((item, index) => (
        <article
          key={`${item.kind}-${item.at}-${index}`}
          className="rounded-lg border border-[var(--c-border)] px-3 py-2.5 space-y-1"
        >
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-xs font-medium text-[var(--c-text)]">{item.title}</span>
            <span className="text-[10px] text-[var(--c-text-secondary)] shrink-0 tabular-nums">
              {new Date(item.at).toLocaleString('zh-CN', { hour12: false })}
            </span>
          </div>
          {item.detail && (
            <div className="text-[11px] text-[var(--c-text)] break-words leading-relaxed">
              <MarkdownRenderer content={item.detail} />
            </div>
          )}
          {item.job_id && (
            <button
              type="button"
              onClick={() => void status.openDetail(item.job_id as string)}
              className="text-[11px] text-[var(--c-accent)] inline-flex items-center gap-0.5 cursor-pointer"
            >
              查看该任务 <ChevronRight size={11} />
            </button>
          )}
        </article>
      ))}
    </div>
  )
}

function ApprovalsTab({
  status,
  onDraftMessage,
}: {
  status: StatusApi
  onDraftMessage?: (text: string) => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)

  if (status.approvals.length === 0) {
    // 中性说明，不是绿色成功也不是红色告警：没有待批是常态。
    return <Empty>没有等待你批准的后台动作。</Empty>
  }

  const act = async (id: string, kind: 'approve' | 'deny') => {
    setBusy(id)
    setNote(null)
    const result =
      kind === 'approve' ? await status.approve(id) : await status.deny(id)
    setBusy(null)
    if (!result.ok) {
      setNote(result.detail ?? `操作失败（${result.status}）`)
    }
  }

  return (
    <div className="space-y-4">
      {note && (
        <p className="text-[11px] text-[var(--c-warning)] border border-[var(--c-warning)]/40 rounded-lg px-3 py-2 leading-relaxed">
          {note}
        </p>
      )}
      {status.acceptedAt && (
        <p className="text-[11px] text-[var(--c-text-secondary)] leading-relaxed">
          已受理，正在重跑。结论会出现在任务的目标会话里；若一分钟后仍没有新的运行记录，
          请回到这里重试。
        </p>
      )}

      {status.approvals.map((pending) => (
        <section key={pending.job_id} className="space-y-2">
          <header className="flex items-start gap-2">
            <ShieldQuestion size={14} className="mt-0.5 text-[var(--c-warning)] shrink-0" />
            <div className="min-w-0">
              <p className="text-xs font-medium text-[var(--c-text)] break-words">
                {pending.prompt}
              </p>
              <p className="text-[10px] text-[var(--c-text-secondary)]">
                结论会投递到 {pending.deliver_to}
              </p>
            </div>
          </header>

          <div className="space-y-1.5">
            {pending.denials.map((denial) => (
              <div
                key={denial.id}
                className="rounded-lg border border-[var(--c-border)] px-3 py-2 space-y-1.5"
              >
                <p className="text-[11px] text-[var(--c-text)] break-all font-mono">
                  {denial.description || denial.tool}
                </p>
                {!denial.approvable && (
                  <p className="text-[10px] text-[var(--c-warning)] leading-relaxed">
                    这一条没有可还原的目标，不能在这里批准——空目标等于让这个工具此后一律放行。
                    请在会话里处理。
                  </p>
                )}
                <div className="flex gap-1.5">
                  <button
                    type="button"
                    disabled={!denial.approvable || busy === denial.id}
                    onClick={() => void act(denial.id, 'approve')}
                    className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md
                               bg-[var(--c-accent)] text-white disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed"
                  >
                    <Check size={11} /> 批准
                  </button>
                  <button
                    type="button"
                    disabled={busy === denial.id}
                    onClick={() => void act(denial.id, 'deny')}
                    className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md
                               border border-[var(--c-border)] text-[var(--c-text-secondary)] cursor-pointer"
                  >
                    <X size={11} /> 不批准
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="rounded-lg bg-[var(--c-surface)] px-3 py-2">
            <p className="text-[10px] text-[var(--c-text-secondary)] mb-1">
              该任务当前已有的预授权（批准会**永久**放行这些目标）
            </p>
            {pending.preauth.length === 0 ? (
              <p className="text-[11px] text-[var(--c-text-secondary)]">还没有</p>
            ) : (
              <ul className="space-y-0.5">
                {pending.preauth.map((entry) => (
                  <li key={`${entry.tool}:${entry.target}`} className="text-[11px] font-mono break-all">
                    {entry.tool}
                    {entry.target ? ` · ${entry.target}` : ' ·（整个工具）'}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {onDraftMessage && (
            <button
              type="button"
              onClick={() => onDraftMessage(`关于任务「${pending.prompt}」，我想换个做法：`)}
              className="text-[11px] text-[var(--c-accent)] cursor-pointer"
            >
              去聊这个任务
            </button>
          )}
        </section>
      ))}
    </div>
  )
}

function UpcomingTab({
  status,
  confirmDelete,
  onAskDelete,
  onCancelDelete,
}: {
  status: StatusApi
  confirmDelete: string | null
  onAskDelete: (id: string) => void
  onCancelDelete: () => void
}) {
  if (status.jobs.length === 0) {
    return <Empty>你还没有定时任务。在聊天里说"每天九点帮我看一下……"就会有一个。</Empty>
  }

  return (
    <div className="space-y-2">
      {status.jobs.map((job) => {
        const expanded = status.detailId === job.id
        return (
          <article
            key={job.id}
            className="rounded-lg border border-[var(--c-border)] overflow-hidden"
          >
            <button
              type="button"
              onClick={() =>
                expanded ? status.closeDetail() : void status.openDetail(job.id)
              }
              className="w-full text-left px-3 py-2.5 space-y-1 cursor-pointer hover:bg-[var(--c-surface)]"
            >
              <div className="flex items-baseline gap-2">
                <span className="flex-1 min-w-0 text-xs font-medium text-[var(--c-text)] break-words">
                  {job.prompt}
                </span>
                <span className="text-[10px] text-[var(--c-text-secondary)] shrink-0 w-14 text-right">
                  {label(job.status)}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] text-[var(--c-text-secondary)]">
                <span>{job.schedule}</span>
                <span aria-hidden="true" className="opacity-40">·</span>
                <span title={job.next_due_at ?? ''}>
                  下次 {describeDue(job.next_due_at)}
                  <span className="opacity-60">（估算）</span>
                </span>
                {job.last_run_status && (
                  <>
                    <span aria-hidden="true" className="opacity-40">·</span>
                    <span>上次 {label(job.last_run_status)}</span>
                  </>
                )}
                {job.unresolved > 0 && (
                  <span className="text-[var(--c-warning)]">
                    {job.unresolved} 条待批
                  </span>
                )}
              </div>
              {job.last_run_summary && !expanded && (
                <p className="text-[11px] text-[var(--c-text-secondary)] line-clamp-2">
                  {job.last_run_summary}
                </p>
              )}
            </button>

            {expanded && (
              <div className="border-t border-[var(--c-border)] px-3 py-2.5 space-y-2.5">
                {status.detail?.runs.length ? (
                  <ul className="space-y-1.5">
                    {status.detail.runs.map((run) => (
                      <li key={run.id} className="text-[11px] space-y-0.5">
                        <div className="flex items-baseline justify-between gap-2">
                          <span className={run.status === 'ok' ? '' : 'text-[var(--c-warning)]'}>
                            {label(run.status)}
                          </span>
                          <span className="text-[10px] text-[var(--c-text-secondary)] tabular-nums">
                            {new Date(run.started_at).toLocaleString('zh-CN', {
                              hour12: false,
                            })}
                          </span>
                        </div>
                        {run.summary && (
                          <div className="text-[var(--c-text)] break-words">
                            <MarkdownRenderer content={run.summary} />
                          </div>
                        )}
                        {run.error && (
                          <p className="text-[var(--c-warning)] whitespace-pre-wrap break-words">
                            {run.error}
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[11px] text-[var(--c-text-secondary)]">
                    还没有运行记录。
                  </p>
                )}

                <div className="flex flex-wrap gap-1.5 pt-1">
                  {job.status === 'paused' ? (
                    <button
                      type="button"
                      onClick={() => void status.resume(job.id)}
                      className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md border border-[var(--c-border)] cursor-pointer"
                    >
                      <Play size={11} /> 恢复
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void status.pause(job.id)}
                      className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md border border-[var(--c-border)] cursor-pointer"
                    >
                      <Pause size={11} /> 暂停
                    </button>
                  )}
                  {confirmDelete === job.id ? (
                    <>
                      <button
                        type="button"
                        onClick={async () => {
                          await status.remove(job.id)
                          onCancelDelete()
                        }}
                        className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md bg-[var(--c-error)] text-white cursor-pointer"
                      >
                        <Trash2 size={11} /> 确认删除
                      </button>
                      <button
                        type="button"
                        onClick={onCancelDelete}
                        className="text-[11px] px-2 py-1 rounded-md border border-[var(--c-border)] cursor-pointer"
                      >
                        取消
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      onClick={() => onAskDelete(job.id)}
                      className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md border border-[var(--c-border)] text-[var(--c-text-secondary)] cursor-pointer"
                    >
                      <Trash2 size={11} /> 删除
                    </button>
                  )}
                </div>
              </div>
            )}
          </article>
        )
      })}
    </div>
  )
}

function IdentityTab({ onDraftMessage }: { onDraftMessage?: (text: string) => void }) {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <span
          aria-hidden="true"
          className="grid place-items-center w-11 h-11 rounded-full bg-[var(--c-surface)] border border-[var(--c-border)] text-lg"
        >
          {BRAND.agentEmoji}
        </span>
        <div>
          <p className="text-sm font-medium text-[var(--c-text)]">{BRAND.agentLabel}</p>
          <p className="text-[11px] text-[var(--c-text-secondary)]">你的个人助理</p>
        </div>
      </div>

      <p className="text-[11px] text-[var(--c-text-secondary)] leading-relaxed">
        换名字与换头像通过聊天完成——这里不提供直接编辑，因为身份是代理与你之间的同一份东西，
        两边各改一半会不一致。
      </p>

      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => onDraftMessage?.('把你的名字改成：')}
          className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md border border-[var(--c-border)] cursor-pointer"
        >
          <UserRound size={11} /> 改名
        </button>
        <button
          type="button"
          onClick={() => onDraftMessage?.('把你的头像换成：')}
          className="inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-md border border-[var(--c-border)] cursor-pointer"
        >
          <UserRound size={11} /> 换头像
        </button>
      </div>
    </div>
  )
}
