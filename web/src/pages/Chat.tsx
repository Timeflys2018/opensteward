import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Activity, FolderOpen, LogOut, Wifi, WifiOff, PanelLeftOpen, Settings } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useChatSocket, FAILED_RECONNECTS_BEFORE_BANNER } from '../hooks/useChatSocket'
import { useSessionLoader } from '../hooks/useSessionLoader'
import { useGlobalKeyboard, type ShortcutBinding } from '../hooks/useGlobalKeyboard'
import {
  useChatStore,
  useSessionStore,
  useUiStore,
  useApprovalStore,
  usePermissionStore,
} from '../stores'
import SessionSidebar from '../components/SessionSidebar'
import ChatArea from '../components/ChatArea'
import ThemeToggle from '../components/ThemeToggle'
import ToolApprovalModal from '../components/ToolApproval'
import ErrorBanner from '../components/ErrorBanner'
import CommandPalette, { type PaletteSelection } from '../components/CommandPalette'
import { useMessageSearch } from '../hooks/useMessageSearch'
import StatusPanel from '../components/StatusPanel'
import SettingsDialog from '../components/SettingsDialog'
import LibraryDialog from '../components/LibraryDialog'
import ShortcutsModal from '../components/ShortcutsModal'
import ConfirmModal from '../components/ConfirmModal'
import { purgeConversation } from '../stores'
import { BRAND } from '../lib/brand'
import type { ContentBlock, ImageBlock, Message } from '../types'

async function createSessionId(token: string | null): Promise<string | null> {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      const res = await fetch('/api/sessions', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      })
      if (res.ok) {
        const data = await res.json()
        if (data?.session_id) return data.session_id as string
      }
    } catch {
      // 网络异常与 5xx 同等对待：再试一次，仍失败就交给调用方报错。
    }
  }
  return null
}

function splitContent(content: string | ContentBlock[]): {
  text: string
  attachments: ImageBlock[]
} {
  if (typeof content === 'string') {
    return { text: content, attachments: [] }
  }
  let text = ''
  const attachments: ImageBlock[] = []
  for (const block of content) {
    if (block.type === 'text') text += (text ? '\n' : '') + block.text
    else if (block.type === 'image') attachments.push(block)
  }
  return { text, attachments }
}

export default function Chat() {
  const { token, userId, logout } = useAuth()
  const { wsState, send, failedReconnects, forceReconnect } = useChatSocket(token, logout)
  const { loadMessagesFor } = useSessionLoader(token, wsState)
  const [loadingHistoryFor, setLoadingHistoryFor] = useState<string | null>(null)
  const [isCreatingSession, setIsCreatingSession] = useState(false)
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const [pendingInputPrefill, setPendingInputPrefill] = useState<{ text: string; nonce: number } | null>(null)
  const [statusOpen, setStatusOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [libraryOpen, setLibraryOpen] = useState(false)
  const [paletteQuery, setPaletteQuery] = useState('')
  const [sessionError, setSessionError] = useState<string | null>(null)
  const [pendingDelete, setPendingDelete] = useState<{ id: string; title: string } | null>(null)
  const handleNewSessionRef = useRef<() => void>(() => {})
  const toggleThemeFn = useUiStore((s) => s.toggleTheme)
  const updateConversations = useSessionStore((s) => s.updateConversations)

  const messagesByConv = useChatStore((s) => s.messagesByConv)
  const streamingText = useChatStore((s) => s.streamingText)
  const isStreaming = useChatStore((s) => s.isStreaming)
  const isQueued = useChatStore((s) => s.isQueued)
  const queuePosition = useChatStore((s) => s.queuePosition)
  const appendMessage = useChatStore((s) => s.appendMessage)
  const clearStreamingState = useChatStore((s) => s.clearStreaming)

  const conversations = useSessionStore((s) => s.conversations)
  const activeConvId = useSessionStore((s) => s.activeConvId)
  const setActiveConvId = useSessionStore((s) => s.setActiveConvId)
  const prependConversation = useSessionStore((s) => s.prependConversation)

  const theme = useUiStore((s) => s.theme)
  const setTheme = useUiStore((s) => s.setTheme)
  const sidebarCollapsed = useUiStore((s) => s.sidebarCollapsed)
  const toggleSidebar = useUiStore((s) => s.toggleSidebar)

  const pendingApproval = useApprovalStore((s) => s.pendingApproval)
  const clearPendingApproval = useApprovalStore((s) => s.clearPendingApproval)

  const currentMessages = activeConvId ? messagesByConv[activeConvId] ?? [] : []

  const handleSelectSessionRef = useRef<(id: string) => void>(() => {})
  useEffect(() => {
    if (conversations.length > 0 && !activeConvId) {
      handleSelectSessionRef.current(conversations[0].id)
    }
  }, [conversations, activeConvId])

  const handleSend = useCallback(
    async (text: string, attachments: ImageBlock[] = []) => {
      let convId = activeConvId
      if (!convId) {
        // 会话必须由服务端真实建立：伪造 id 会把每条消息发往服务端从未创建的会话，
        // 历史与跨会话记忆随之静默丢失。建不出来就明确报错并保住用户已输入的文字。
        const created = await createSessionId(token)
        if (!created) {
          setSessionError(
            '无法开始新会话：服务端没有创建成功。消息仍留在输入框里，请重试。',
          )
          setPendingInputPrefill({ text, nonce: Date.now() })
          return
        }
        convId = created
        setSessionError(null)
        setActiveConvId(convId)
        prependConversation({
          id: convId,
          title: text.slice(0, 30) || 'New chat',
          updatedAt: Date.now(),
          active: true,
        })
      }

      const userContent: string | ContentBlock[] =
        attachments.length > 0
          ? [
              ...attachments,
              ...(text.length > 0 ? [{ type: 'text' as const, text }] : []),
            ]
          : text

      const userMsg: Message = {
        id: `usr_${Date.now()}`,
        role: 'user',
        content: userContent,
        timestamp: Date.now(),
      }
      appendMessage(convId, userMsg)
      const tier = usePermissionStore.getState().tier
      send({
        type: 'chat.send',
        conversation_id: convId,
        content: text,
        tier,
        ...(attachments.length > 0 ? { attachments } : {}),
      })
    },
    [
      activeConvId,
      appendMessage,
      prependConversation,
      send,
      setActiveConvId,
      token,
    ],
  )

  const handleAbort = useCallback(() => {
    if (activeConvId) {
      send({ type: 'chat.abort', conversation_id: activeConvId })
    }
  }, [activeConvId, send])

  const handleSelectSession = useCallback(
    async (convId: string) => {
      setActiveConvId(convId)
      // 窄屏下侧栏是浮层：选完就把浮层收掉，否则它一直盖住聊天列。
      if (typeof window !== 'undefined' && window.innerWidth < 768) {
        useUiStore.getState().setSidebarCollapsed(true)
      }
      const cached = useChatStore.getState().messagesByConv[convId]
      if (cached && cached.length > 0) return
      setLoadingHistoryFor(convId)
      try {
        await loadMessagesFor(convId)
      } finally {
        setLoadingHistoryFor((current) => (current === convId ? null : current))
      }
    },
    [loadMessagesFor, setActiveConvId],
  )

  const handleNewSession = useCallback(async () => {
    setIsCreatingSession(true)
    try {
      const res = await fetch('/api/sessions', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!res.ok) return
      const data = await res.json()
      const newId = data.session_id
      prependConversation({
        id: newId,
        title: 'New chat',
        updatedAt: Date.now(),
        active: true,
      })
      setActiveConvId(newId)
      clearStreamingState()
    } catch {} finally {
      setIsCreatingSession(false)
    }
  }, [clearStreamingState, prependConversation, setActiveConvId, token])

  const handleRenameSession = useCallback(
    async (convId: string, title: string) => {
      const previous =
        useSessionStore.getState().conversations.find((c) => c.id === convId)?.title ?? null
      updateConversations((list) =>
        list.map((c) => (c.id === convId ? { ...c, title } : c)),
      )
      try {
        const res = await fetch(`/api/sessions/${encodeURIComponent(convId)}`, {
          method: 'PATCH',
          headers: {
            Authorization: `Bearer ${token}`,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ title }),
        })
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
      } catch {
        updateConversations((list) =>
          list.map((c) => (c.id === convId ? { ...c, title: previous ?? c.title } : c)),
        )
      }
    },
    [token, updateConversations],
  )

  const handleDeleteRequest = useCallback(
    (convId: string) => {
      const conv = useSessionStore.getState().conversations.find((c) => c.id === convId)
      setPendingDelete({ id: convId, title: conv?.title || 'this session' })
    },
    [],
  )

  const handleDeleteConfirm = useCallback(async () => {
    if (!pendingDelete) return
    const convId = pendingDelete.id
    setPendingDelete(null)
    const wasActive = useSessionStore.getState().activeConvId === convId
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(convId)}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!res.ok && res.status !== 204) throw new Error(`HTTP ${res.status}`)
    } catch {
      return
    }
    const nextActive = purgeConversation(convId)
    if (wasActive) {
      setActiveConvId(nextActive)
      if (nextActive) {
        await loadMessagesFor(nextActive)
      } else {
        clearStreamingState()
      }
    }
  }, [clearStreamingState, loadMessagesFor, pendingDelete, setActiveConvId, token])

  const handleRetryMessage = useCallback(
    (errorMessageId: string) => {
      if (!activeConvId) return
      const all = useChatStore.getState().messagesByConv[activeConvId] ?? []
      const errIdx = all.findIndex((m) => m.id === errorMessageId)
      if (errIdx < 0) return
      let lastUser: Message | null = null
      for (let i = errIdx - 1; i >= 0; i--) {
        if (all[i].role === 'user') {
          lastUser = all[i]
          break
        }
      }
      if (!lastUser) return
      const { text, attachments } = splitContent(lastUser.content)
      const tier = usePermissionStore.getState().tier
      send({
        type: 'chat.send',
        conversation_id: activeConvId,
        content: text,
        tier,
        ...(attachments.length > 0 ? { attachments } : {}),
      })
    },
    [activeConvId, send],
  )

  const handleApproval = useCallback(
    (approved: boolean) => {
      if (!pendingApproval) return
      send({
        type: 'tool.approve',
        conversation_id: pendingApproval.conversationId,
        tool_call_id: pendingApproval.toolCallId,
        approved,
      })
      clearPendingApproval()
    },
    [clearPendingApproval, pendingApproval, send],
  )

  useEffect(() => {
    handleNewSessionRef.current = handleNewSession
  }, [handleNewSession])

  useEffect(() => {
    handleSelectSessionRef.current = handleSelectSession
  }, [handleSelectSession])

  const search = useMessageSearch(token, paletteQuery, commandPaletteOpen)

  const handlePaletteSelect = useCallback(
    (selection: PaletteSelection) => {
      if (selection.kind === 'session') {
        void handleSelectSession(selection.sessionId)
        return
      }
      if (selection.kind === 'message') {
        // 跳到那条消息所在的会话。定位到具体气泡需要消息锚点，先打开会话。
        void handleSelectSession(selection.sessionId)
        return
      }
      if (selection.kind === 'slash') {
        setPendingInputPrefill({ text: `${selection.command} `, nonce: Date.now() })
        return
      }
      switch (selection.action.kind) {
        case 'new-session':
          handleNewSessionRef.current()
          break
        case 'toggle-theme':
          toggleThemeFn()
          break
        case 'toggle-sidebar':
          toggleSidebar()
          break
        case 'show-shortcuts':
          setShortcutsOpen(true)
          break
        case 'set-tier':
          usePermissionStore.getState().setTier(selection.action.tier)
          break
      }
    },
    [handleSelectSession, toggleSidebar, toggleThemeFn],
  )

  const shortcutBindings = useMemo<ShortcutBinding[]>(
    () => [
      {
        modifier: 'mod',
        key: 'k',
        handler: () => {
          setShortcutsOpen(false)
          setCommandPaletteOpen(true)
        },
      },
      {
        modifier: 'mod',
        key: 'n',
        handler: () => handleNewSessionRef.current(),
      },
      {
        modifier: 'mod',
        key: '\\',
        handler: () => toggleSidebar(),
      },
      {
        modifier: 'mod',
        key: '/',
        handler: () => {
          setCommandPaletteOpen(false)
          setShortcutsOpen(true)
        },
      },
      {
        // `Cmd+\` 仍然只切会话列表；状态面板用单独的键，两者不抢同一个。
        modifier: 'mod',
        key: 'j',
        handler: () => setStatusOpen((v) => !v),
      },
      {
        modifier: 'mod',
        key: ',',
        handler: () => setSettingsOpen((v) => !v),
      },
      {
        // ⌘L 在 macOS 被浏览器地址栏占用，事件不投递给页面；⇧⌘L 才能收到。
        modifier: 'mod+shift',
        key: 'l',
        handler: () => setLibraryOpen((v) => !v),
      },
    ],
    [toggleSidebar],
  )

  useGlobalKeyboard(shortcutBindings)

  const wsIndicator =
    wsState === 'ready' ? (
      <Wifi size={14} className="text-[var(--c-success)]" />
    ) : (
      <WifiOff size={14} className="text-[var(--c-error)]" />
    )

  return (
    <div className="h-screen flex flex-col bg-[var(--c-bg)] text-[var(--c-text)]">
      <header className="flex items-center justify-between h-13 px-4 shrink-0 bg-[var(--c-bg)]">
        <div className="flex items-center gap-2">
          {sidebarCollapsed && (
            <button
              type="button"
              onClick={toggleSidebar}
              aria-label="Open sessions"
              title="Open sessions"
              className="md:hidden p-1.5 -ml-1 rounded-md hover:bg-[var(--c-surface)] text-[var(--c-text-secondary)] cursor-pointer"
            >
              <PanelLeftOpen size={16} />
            </button>
          )}
          <span className="inline-flex items-center gap-2 text-sm font-display font-semibold tracking-tight">
            <span aria-hidden="true">{BRAND.agentEmoji}</span>
            <span>{BRAND.agentLabel}</span>
          </span>
          {wsIndicator}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setLibraryOpen(true)}
            title="Library：产品替你产出的文件"
            aria-label="打开 Library"
            className="p-1.5 rounded-lg text-[var(--c-text-secondary)] hover:bg-[var(--c-surface)]
                       hover:text-[var(--c-text)] transition-colors cursor-pointer"
          >
            <FolderOpen size={14} />
          </button>
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            title="设置（连接器 / 外观 / 权限档）"
            aria-label="打开设置"
            className="p-1.5 rounded-lg text-[var(--c-text-secondary)] hover:bg-[var(--c-surface)]
                       hover:text-[var(--c-text)] transition-colors cursor-pointer"
          >
            <Settings size={14} />
          </button>
          {userId && (
            <button
              type="button"
              onClick={() => setStatusOpen(true)}
              title="状态：Activity / Approvals / Upcoming / Identity"
              aria-label="打开状态面板"
              className="hidden sm:inline-flex items-center gap-1.5 mr-1 px-2 py-1 rounded-lg
                         text-xs text-[var(--c-text-secondary)] hover:bg-[var(--c-surface)]
                         hover:text-[var(--c-text)] transition-colors cursor-pointer"
            >
              <Activity size={14} />
              <span>{userId}</span>
            </button>
          )}
          <ThemeToggle theme={theme} onChange={setTheme} />
          <button
            onClick={logout}
            className="p-2 rounded-lg hover:bg-[var(--c-surface)] text-[var(--c-text-secondary)]
                       hover:text-[var(--c-text)] transition-colors cursor-pointer"
            title="Sign out"
          >
            <LogOut size={16} />
          </button>
        </div>
      </header>

      <div className="flex flex-1 overflow-hidden relative">
        <SessionSidebar
          conversations={conversations}
          activeId={activeConvId}
          onSelect={handleSelectSession}
          onNew={handleNewSession}
          onRename={handleRenameSession}
          onDeleteRequest={handleDeleteRequest}
          collapsed={sidebarCollapsed}
          onToggle={toggleSidebar}
          isCreatingSession={isCreatingSession}
        />

        <div className="flex flex-1 flex-col min-h-0 min-w-0">
          {(() => {
            const reconnecting = failedReconnects >= FAILED_RECONNECTS_BEFORE_BANNER
            return (
              <ErrorBanner
                visible={reconnecting || sessionError !== null}
                message={reconnecting ? undefined : (sessionError ?? undefined)}
                actionLabel={reconnecting ? undefined : 'Dismiss'}
                onReconnect={reconnecting ? forceReconnect : () => setSessionError(null)}
              />
            )
          })()}

          <ChatArea
            messages={currentMessages}
            streamingText={streamingText}
            isStreaming={isStreaming}
            isQueued={isQueued}
            queuePosition={queuePosition}
            isLoadingHistory={loadingHistoryFor === activeConvId}
            prefillInput={pendingInputPrefill}
            onSend={handleSend}
            onAbort={handleAbort}
            onRetryMessage={handleRetryMessage}
          />
        </div>
      </div>

      {pendingApproval && (
        <ToolApprovalModal
          approval={pendingApproval}
          onApprove={() => handleApproval(true)}
          onReject={() => handleApproval(false)}
        />
      )}

      <StatusPanel
        open={statusOpen}
        onClose={() => setStatusOpen(false)}
        onDraftMessage={(text) => {
          setStatusOpen(false)
          setPendingInputPrefill({ text, nonce: Date.now() })
        }}
      />

      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />

      <LibraryDialog open={libraryOpen} onClose={() => setLibraryOpen(false)} />

      <CommandPalette
        open={commandPaletteOpen}
        conversations={conversations}
        messageHits={search.hits}
        messagePending={search.pending}
        onQueryChange={setPaletteQuery}
        theme={theme}
        onClose={() => setCommandPaletteOpen(false)}
        onSelect={handlePaletteSelect}
      />

      <ShortcutsModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />

      <ConfirmModal
        open={pendingDelete !== null}
        title="Delete session?"
        message={`"${pendingDelete?.title ?? ''}" will be permanently deleted, including its messages. This cannot be undone.`}
        confirmLabel="Delete"
        destructive
        onConfirm={handleDeleteConfirm}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  )
}
