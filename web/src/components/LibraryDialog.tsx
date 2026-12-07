/**
 * Library：让用户看到产品替他产出了什么。
 *
 * 两条界面纪律：
 *
 * - **空集合说"还没有产生过产物"，不说"加载失败"。** 两者必须分开显示。
 * - **截断要显式提示。** 静默少列会让用户以为文件丢了。
 */
import { useEffect, useRef, useState } from 'react'
import { ChevronRight, Download, FileText, FolderOpen, Image as ImageIcon, X } from 'lucide-react'

import { useAuth } from '../context/AuthContext'
import { formatSize, useLibrary, type LibraryCollection } from '../hooks/useLibrary'

interface Props {
  open: boolean
  onClose: () => void
}

function kindIcon(name: string, kind: 'file' | 'directory') {
  if (kind === 'directory') return <FolderOpen size={13} className="shrink-0" />
  if (/\.(png|jpe?g|gif|webp|svg)$/i.test(name)) return <ImageIcon size={13} className="shrink-0" />
  return <FileText size={13} className="shrink-0" />
}

export default function LibraryDialog({ open, onClose }: Props) {
  const { token } = useAuth()
  const dialogRef = useRef<HTMLDivElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const [activeCollection, setActiveCollection] = useState<LibraryCollection | null>(null)
  const [subPath, setSubPath] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const library = useLibrary(token, open)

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

  useEffect(() => {
    if (!open || !activeCollection) return
    void library.loadEntries(activeCollection.id, subPath)
  }, [open, activeCollection, subPath, library.loadEntries])

  if (!open) return null

  const openCollection = (collection: LibraryCollection) => {
    setActiveCollection(collection)
    setSubPath('')
    setSelected(null)
  }

  const activateEntry = async (path: string, kind: 'file' | 'directory') => {
    if (!activeCollection) return
    if (kind === 'directory') {
      setSubPath(path)
      setSelected(null)
      return
    }
    setSelected(path)
    await library.loadPreview(activeCollection.id, path)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-label="Library">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-[2px]" onClick={onClose} />
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="relative w-full max-w-3xl max-h-[85vh] flex flex-col rounded-xl
                   bg-[var(--c-surface)] border border-[var(--c-border)] shadow-xl outline-none"
      >
        <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--c-border)]">
          <div className="flex items-center gap-2 text-sm font-medium min-w-0">
            <span>Library</span>
            {activeCollection && (
              <>
                <ChevronRight size={13} className="text-[var(--c-text-secondary)] shrink-0" />
                <button
                  type="button"
                  onClick={() => {
                    setActiveCollection(null)
                    setSubPath('')
                    setSelected(null)
                  }}
                  className="truncate text-[var(--c-text-secondary)] hover:text-[var(--c-text)] cursor-pointer"
                >
                  {activeCollection.title}
                </button>
                {subPath && (
                  <>
                    <ChevronRight size={13} className="text-[var(--c-text-secondary)] shrink-0" />
                    <span className="truncate font-medium">{subPath}</span>
                  </>
                )}
              </>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭 Library"
            className="p-1.5 rounded-md hover:bg-[var(--c-bg)] text-[var(--c-text-secondary)] cursor-pointer"
          >
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3 pb-4">
          {!token && (
            <p className="text-xs text-[var(--c-text-secondary)]">登录后才能浏览产物。</p>
          )}
          {library.error && <p className="text-xs text-[var(--c-error)] mb-2">{library.error}</p>}

          {!activeCollection && (
            <div className="space-y-2">
              {library.collections.map((collection) => (
                <button
                  key={collection.id}
                  type="button"
                  onClick={() => openCollection(collection)}
                  className="w-full flex items-start justify-between gap-3 p-3 rounded-lg text-left
                             border border-[var(--c-border)] hover:bg-[var(--c-bg)] cursor-pointer"
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium">{collection.title}</div>
                    <p className="mt-0.5 text-xs text-[var(--c-text-secondary)]">
                      {collection.description}
                    </p>
                    <p className="mt-1 text-[11px] text-[var(--c-text)]">
                      {collection.count > 0 ? (
                        `${collection.count} 项`
                      ) : (
                        <span className="text-[var(--c-text-secondary)] italic">暂无产物</span>
                      )}
                    </p>
                  </div>
                  <ChevronRight
                    size={14}
                    aria-hidden="true"
                    className="shrink-0 mt-0.5 text-[var(--c-text-secondary)]"
                  />
                </button>
              ))}
              {token && library.collections.length === 0 && !library.error && (
                <p className="text-xs text-[var(--c-text-secondary)]">暂无集合。</p>
              )}
            </div>
          )}

          {activeCollection && (
            <div className="space-y-1">
              {subPath && (
                <button
                  type="button"
                  onClick={() => {
                    const parent = subPath.split('/').slice(0, -1).join('/')
                    setSubPath(parent)
                    setSelected(null)
                  }}
                  className="w-full text-left text-xs px-2 py-1.5 rounded hover:bg-[var(--c-bg)]
                             text-[var(--c-text)] cursor-pointer"
                >
                  ← 返回上级
                </button>
              )}

              {library.entries.length === 0 && (
                <p className="text-xs text-[var(--c-text-secondary)] px-2 py-3">
                  这里还没有产生过产物。
                </p>
              )}

              {library.entries.map((entry) => (
                <div key={entry.path}>
                  <button
                    type="button"
                    onClick={() => void activateEntry(entry.path, entry.kind)}
                    aria-current={selected === entry.path ? 'true' : undefined}
                    className={`w-full flex items-center gap-2 px-2 py-1.5 rounded text-left text-xs
                                hover:bg-[var(--c-bg)] cursor-pointer border-l-2 ${
                                  selected === entry.path
                                    ? 'bg-[var(--c-border)]/40 border-[var(--c-accent)] font-medium'
                                    : 'border-transparent'
                                }`}
                  >
                    <span className="text-[var(--c-text-secondary)]">
                      {kindIcon(entry.name, entry.kind)}
                    </span>
                    <span className="flex-1 truncate">{entry.name}</span>
                    <span className="text-[11px] text-[var(--c-text-secondary)] shrink-0">
                      {entry.kind === 'directory' ? '' : formatSize(entry.size)}
                    </span>
                    {entry.kind === 'directory' && (
                      <ChevronRight
                        size={12}
                        aria-hidden="true"
                        className="shrink-0 text-[var(--c-text-secondary)]"
                      />
                    )}
                  </button>

                  {selected === entry.path && library.preview && (
                    <div className="mt-2 mb-3 ml-5 mr-0 rounded border border-[var(--c-border)] bg-[var(--c-bg)] p-2">
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="text-[11px] text-[var(--c-text)] font-medium truncate">
                          {entry.name}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            void library.download(activeCollection.id, entry.path, entry.name)
                          }
                          className="inline-flex items-center gap-1 text-[11px] text-[var(--c-accent)] hover:underline shrink-0 cursor-pointer"
                        >
                          <Download size={11} />
                          下载
                        </button>
                      </div>
                      {library.preview.binary ? (
                        <p className="text-[11px] text-[var(--c-text-secondary)]">
                          二进制文件（{library.preview.content_type}，{formatSize(library.preview.size)}），
                          无法作为文本预览。
                        </p>
                      ) : (
                        <>
                          <pre className="text-[11px] whitespace-pre-wrap break-all max-h-60 overflow-y-auto text-[var(--c-text)]">
                            {library.preview.text}
                          </pre>
                          {library.preview.truncated && (
                            <p className="mt-1 text-[11px] text-[var(--c-warning)]">
                              内容已截断，完整大小 {formatSize(library.preview.size)}
                            </p>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              ))}

              {library.truncated && (
                <p className="text-[11px] text-[var(--c-warning)] px-2 pt-1">
                  条目过多，仅显示前 500 项。
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
