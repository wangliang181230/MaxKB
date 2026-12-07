/**
 * 工具调试参数历史：前端 localStorage 缓存通用逻辑（最多保留最近 10 次）
 */
const HISTORY_LIMIT = 10

export interface DebugHistoryItem {
  time: number
  [key: string]: any
}

export const hashCode = (str: string) => {
  let hash = 0
  for (let i = 0; i < str.length; i++) {
    hash = (hash * 31 + str.charCodeAt(i)) | 0
  }
  return Math.abs(hash).toString(36)
}

export const readDebugHistory = (key: string): DebugHistoryItem[] => {
  if (!key) return []
  try {
    const list = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(list) ? list.slice(0, HISTORY_LIMIT) : []
  } catch (e) {
    return []
  }
}

/**
 * 追加一条历史快照：与最近一次参数相同（忽略时间）则不重复记录，超出条数自动裁剪
 */
export const pushDebugHistory = (
  key: string,
  list: DebugHistoryItem[],
  item: DebugHistoryItem,
): DebugHistoryItem[] => {
  if (!key) return list
  if (
    list.length > 0 &&
    JSON.stringify({ ...list[0], time: 0 }) === JSON.stringify({ ...item, time: 0 })
  ) {
    return list
  }
  const next = [item, ...list].slice(0, HISTORY_LIMIT)
  try {
    localStorage.setItem(key, JSON.stringify(next))
  } catch (e) {
    // 浏览器不允许写入 localStorage 时忽略
  }
  return next
}

export const clearDebugHistory = (key: string) => {
  if (!key) return
  try {
    localStorage.removeItem(key)
  } catch (e) {
    // ignore
  }
}

/**
 * 删除单条历史快照，并同步持久化
 */
export const removeDebugHistory = (
  key: string,
  list: DebugHistoryItem[],
  index: number,
): DebugHistoryItem[] => {
  const next = list.filter((_, i) => i !== index)
  if (!key) return next
  try {
    localStorage.setItem(key, JSON.stringify(next))
  } catch (e) {
    // 浏览器不允许写入 localStorage 时忽略
  }
  return next
}

/**
 * 参数值是否为空：空值不写入历史记录（0 与 false 视为有效值）
 */
export const isDebugValueEmpty = (value: any): boolean => {
  if (value === undefined || value === null) return true
  if (typeof value === 'string') return value.trim() === ''
  if (Array.isArray(value)) return value.length === 0
  if (typeof value === 'object') return Object.keys(value).length === 0
  return false
}

/**
 * 密码等敏感值展示脱敏：保留首尾字符，中间用 * 替代
 */
export const maskSecret = (value: any) => {
  const text = String(value ?? '')
  if (text.length <= 2) return '******'
  return `${text[0]}${'*'.repeat(6)}${text[text.length - 1]}`
}

/**
 * 历史选项展示文本：时间 | 参数预览
 */
export const formatHistoryPreview = (
  time: number,
  pairs: Array<{ name: string; value: any }>,
) => {
  const values = (pairs || [])
    .filter((f) => f.value !== '' && f.value !== undefined && f.value !== null)
    .map((f) => `${f.name}: ${typeof f.value === 'object' ? JSON.stringify(f.value) : f.value}`)
    .join(', ')
  const preview = values.length > 30 ? `${values.slice(0, 30)}...` : values || '-'
  return `${new Date(time).toLocaleString()} | ${preview}`
}

/**
 * 历史明细展示文本（hover 提示用）：展示所有参数，每个参数独占一行
 */
export const formatHistoryDetail = (
  time: number,
  sections: Array<{ title?: string; pairs: Array<{ name: string; value: any }> }>,
) => {
  const lines: string[] = [new Date(time).toLocaleString()]
  for (const section of sections || []) {
    for (const f of section.pairs || []) {
      const value =
        typeof f.value === 'object' && f.value !== null ? JSON.stringify(f.value) : f.value ?? ''
      const text = String(value)
      lines.push(`${section.title ? `[${section.title}] ` : ''}${f.name}: ${text.length > 200 ? `${text.slice(0, 200)}...` : text}`)
    }
  }
  return lines.join('\n')
}
