/**
 * 位运算排序工具函数
 * 高16位-整数，低16位-小数
 */

const FRACTION_BITS = 16
const FRACTION_MASK = 0xffff

// 编码32位整数
function encode(integer: number, fraction = 0) {
  return (integer << FRACTION_BITS) | (fraction & FRACTION_MASK)
}

// 计算两个位置中间值
function mid(pos1: number, pos2: number) {
  const midPos = (pos1 + pos2) >> 1
  if (midPos === pos1 || midPos === pos2) {
    return null
  }
  return midPos
}

// 重平衡，相邻位差小于2时，无法插入
// positions - { nodeId: position }
function rebalance(positions: any) {
  const sorted = Object.entries(positions).sort((a: any, b: any) => a[1] - b[1])

  const rebalanced = {} as Record<string, number>
  sorted.forEach(([nodeId], index) => {
    rebalanced[nodeId] = encode(index + 1, 0)
  })
  return rebalanced
}

// 将目录树递归展平为 id -> name 映射，用于列表卡片展示所属目录
function buildFolderNameMap(tree: any[]): Record<string, string> {
  const map: Record<string, string> = {}
  const walk = (list: any[]) => {
    list?.forEach((item) => {
      map[String(item.id)] = item.name
      if (item.children?.length) {
        walk(item.children)
      }
    })
  }
  walk(tree || [])
  return map
}

// 获取资源所属目录名，查不到时回退为根目录名（与根目录统计全部资源的口径一致）
function getFolderName(
  folderId: string | undefined | null,
  folderNameMap: Record<string, string>,
  rootName?: string,
) {
  return folderNameMap[String(folderId)] ?? rootName ?? ''
}

export { encode, rebalance, mid, buildFolderNameMap, getFolderName }
