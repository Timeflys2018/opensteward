export const SUBAGENT_COLOR_PALETTE: Readonly<Record<string, string>> = {
  oracle: '#a855f7',
  explore: '#22c55e',
  librarian: '#3b82f6',
  adversarial: '#f97316',
}

export const SUBAGENT_FALLBACK_COLOR = '#94a3b8'

export function colorForSubagent(name: string): string {
  return SUBAGENT_COLOR_PALETTE[name] ?? SUBAGENT_FALLBACK_COLOR
}

export function statusIcon(status: string): string {
  switch (status) {
    case 'completed':
      return '✓'
    case 'failed':
      return '✕'
    case 'aborted':
      return '⏹'
    case 'tool_running':
    case 'tool_calling':
      return '◌'
    case 'thinking':
      return '…'
    default:
      return '·'
  }
}
