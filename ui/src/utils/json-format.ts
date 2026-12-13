/**
 * 结构化输出（json_object / json_schema）回答的展示格式化。
 *
 * 后端流式输出会把 JSON 包进 ```json 代码块，这里在流式结束后把代码块内容重排为
 * 换行 + 2 空格缩进。只处理前端展示副本，接口返回、落库数据与节点输出变量都不受影响。
 */

const JSON_FENCE_PATTERN = /```json[ \t]*\r?\n([\s\S]*?)```/g

/**
 * 把文本里的 ```json 代码块格式化为 2 空格缩进。
 * 非法定 JSON、标量（数字/字符串等）保持原样，避免破坏展示。
 */
export function formatJsonCodeBlocks(content: string): string {
  if (!content || !content.includes('```json')) {
    return content
  }
  return content.replace(JSON_FENCE_PATTERN, (block, body: string) => {
    let parsed: any
    try {
      parsed = JSON.parse(body)
    } catch (e) {
      // 中途停止等原因导致 JSON 不完整时保持原样
      return block
    }
    if (parsed === null || typeof parsed !== 'object') {
      return block
    }
    return '```json\n' + JSON.stringify(parsed, null, 2) + '\n```'
  })
}

/**
 * 结构化输出时把回答包成 ```json 代码块（仅用于展示）。
 *
 * 执行详情等场景拿到的是节点落库的原始 JSON（流式围栏不入库），展示时在此补上围栏并
 * 按 2 个空格缩进重排。不是合法 JSON（模型未按格式返回）或已含围栏时不重复包裹。
 */
export function formatStructuredAnswerJson(content: any, structured: boolean): string {
  if (typeof content !== 'string' || !content) {
    return content
  }
  if (!structured) {
    return content
  }
  if (content.includes('```json')) {
    return formatJsonCodeBlocks(content)
  }
  let parsed: any
  try {
    parsed = JSON.parse(content.trim())
  } catch (e) {
    // 模型没按 JSON 返回时保持原样，避免包出一个内容错乱的代码块
    return content
  }
  if (parsed === null || typeof parsed !== 'object') {
    return content
  }
  return '```json\n' + JSON.stringify(parsed, null, 2) + '\n```'
}

/**
 * 格式化一条对话记录中用于展示的回答内容（answer_text_list 与 answer_text 的前端副本）。
 */
export function formatChatAnswerJson(chat: any) {
  if (!chat) {
    return
  }
  const answer_text_list = chat.answer_text_list
  if (Array.isArray(answer_text_list)) {
    answer_text_list.forEach((group: any, group_index: number) => {
      // 兼容历史数据里整组直接是字符串的情况
      if (typeof group === 'string') {
        answer_text_list[group_index] = formatJsonCodeBlocks(group)
        return
      }
      // 兼容单个对象（非数组）分组
      if (group && typeof group === 'object' && !Array.isArray(group)) {
        if (typeof group.content === 'string') {
          group.content = formatJsonCodeBlocks(group.content)
        }
        return
      }
      if (!Array.isArray(group)) {
        return
      }
      group.forEach((answer: any, index: number) => {
        if (typeof answer === 'string') {
          group[index] = formatJsonCodeBlocks(answer)
        } else if (answer && typeof answer.content === 'string') {
          answer.content = formatJsonCodeBlocks(answer.content)
        }
      })
    })
  }
  if (typeof chat.answer_text === 'string' && chat.answer_text) {
    chat.answer_text = formatJsonCodeBlocks(chat.answer_text)
  }
}
