import type { SubagentProgressItem } from '../types'
import { colorForSubagent, statusIcon } from './subagent_palette'

interface Props {
  items: SubagentProgressItem[]
}

export default function SubagentTrace({ items }: Props) {
  if (items.length === 0) return null

  const sorted = [...items].sort((a, b) =>
    a.sub_session_id.localeCompare(b.sub_session_id),
  )

  return (
    <div className="px-3 py-2 space-y-1">
      <div className="text-[10px] uppercase tracking-wider text-[var(--c-text-secondary)]">
        Sub-agents ({sorted.length})
      </div>
      {sorted.map((item) => (
        <SubagentRow key={item.sub_session_id} item={item} />
      ))}
    </div>
  )
}

function SubagentRow({ item }: { item: SubagentProgressItem }) {
  const color = colorForSubagent(item.subagent_name)
  const icon = statusIcon(item.partial_status)
  const isTerminal =
    item.partial_status === 'completed' ||
    item.partial_status === 'failed' ||
    item.partial_status === 'aborted'

  const trailing = item.current_tool
    ? `· ${item.current_tool}`
    : isTerminal
      ? `· ${item.partial_status}`
      : `· ${item.partial_status}`

  return (
    <div
      className="flex items-center gap-2 pl-2 text-[var(--c-text)]"
      style={{
        borderLeft: `3px solid ${color}`,
      }}
    >
      <span style={{ color }} className="shrink-0 w-3 text-center">
        {icon}
      </span>
      <span className="font-semibold shrink-0" style={{ color }}>
        {item.subagent_name}
      </span>
      <span className="text-[var(--c-text-secondary)] shrink-0">
        turn {item.turn}/{item.max_turns}
      </span>
      <span className="text-[var(--c-text-secondary)] truncate">{trailing}</span>
      <span className="text-[10px] text-[var(--c-text-secondary)] ml-auto shrink-0">
        {item.duration_so_far.toFixed(1)}s
      </span>
    </div>
  )
}
