export interface ToolCalls {
  type: string
  icon?: string
  title: string
  content: any
  run_time?: number
  tool_id?: string
  tool_record_id?: string
  tool_call_id?: string
  args_tokens?: { in: number; out: number }
}
