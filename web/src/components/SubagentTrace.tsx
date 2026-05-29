import type { SubagentProgressItem } from '../types'
import { colorForSubagent, statusIcon } from './subagent_palette'

interface Props {
  items: SubagentProgressItem[]
}

const SYNTHETIC_PREFIX = '$synthetic:'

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

function chainBorderColor(chainId: string): string {
  let hash = 0
  for (let i = 0; i < chainId.length; i++) {
    hash = (hash << 5) - hash + chainId.charCodeAt(i)
    hash |= 0
  }
  const hue = Math.abs(hash) % 360
  return `hsl(${hue}, 50%, 55%)`
}

function parseSynthetic(name: string): { eventType: string; target: string } | null {
  if (!name.startsWith(SYNTHETIC_PREFIX)) return null
  const rest = name.slice(SYNTHETIC_PREFIX.length)
  const idx = rest.indexOf(':')
  if (idx < 0) return { eventType: rest, target: '' }
  return { eventType: rest.slice(0, idx), target: rest.slice(idx + 1) }
}

function SubagentRow({ item }: { item: SubagentProgressItem }) {
  const synthetic = parseSynthetic(item.subagent_name)
  if (synthetic) {
    return <SyntheticRow item={item} synthetic={synthetic} />
  }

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

  const hasChain = !!item.handoff_chain_id
  const borderTop = hasChain
    ? `2px dashed ${chainBorderColor(item.handoff_chain_id ?? '')}`
    : undefined

  return (
    <div
      className="flex items-center gap-2 pl-2 text-[var(--c-text)]"
      style={{
        borderLeft: `3px solid ${color}`,
        borderTop,
      }}
    >
      <span style={{ color }} className="shrink-0 w-3 text-center">
        {icon}
      </span>
      {item.from_subagent && (
        <span
          className="text-[var(--c-text-secondary)] shrink-0"
          title={`Chain origin: ${item.from_subagent}`}
        >
          ↳ from {item.from_subagent} ·
        </span>
      )}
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

function SyntheticRow({
  item,
  synthetic,
}: {
  item: SubagentProgressItem
  synthetic: { eventType: string; target: string }
}) {
  const isCapExceeded = synthetic.eventType === 'chain_cap_exceeded'
  const label = isCapExceeded
    ? `chain capped: ${synthetic.target}`
    : `${synthetic.eventType}: ${synthetic.target}`
  const icon = isCapExceeded ? '⛔' : 'ℹ'
  const color = isCapExceeded ? '#ef4444' : '#94a3b8'
  const borderTop = item.handoff_chain_id
    ? `2px dashed ${chainBorderColor(item.handoff_chain_id)}`
    : undefined
  return (
    <div
      className="flex items-center gap-2 pl-2 text-[var(--c-text)]"
      style={{
        borderLeft: `3px solid ${color}`,
        borderTop,
      }}
    >
      <span style={{ color }} className="shrink-0 w-3 text-center">
        {icon}
      </span>
      {item.from_subagent && (
        <span className="text-[var(--c-text-secondary)] shrink-0">
          ↳ from {item.from_subagent} ·
        </span>
      )}
      <span className="font-semibold shrink-0" style={{ color }}>
        {label}
      </span>
    </div>
  )
}
