import type { Dict } from './common'
interface modelRequest {
  name: string
  model_type: string
  model_name: string
}

interface Provider {
  /**
   * 供应商代号
   */
  provider: string
  /**
   * 供应商名称
   */
  name: string
  /**
   * 供应商icon
   */
  icon: string
  /**
   * 供应商相关页面（页面标识 -> 地址）：official_website / model_plaza / api_document / api_key
   */
  site_map?: Record<string, string>
  /**
   * 该供应商下的模型数量
   */
  model_count?: number
}

interface ListModelRequest {
  /**
   * 模型名称
   */
  name?: string
  /**
   * 模型类型
   */
  model_type?: string
  /**
   * 基础模型名称
   */
  model_name?: string
  /**
   * 供应商
   */
  provider?: string

  workspace_id?: string
}

interface Model {
  /**
   * 主键id
   */
  id: string
  /**
   * 模型名
   */
  name: string
  /**
   * 模型类型
   */
  model_type: string
  user_id: string
  username: string
  nick_name: string
  /**
   * 基础模型
   */
  model_name: string
  /**
   * 认证信息
   */
  credential: any
  /**
   * 供应商
   */
  provider: string
  /**
   * 状态
   */
  status: 'SUCCESS' | 'DOWNLOAD' | 'ERROR' | 'PAUSE_DOWNLOAD'
  /**
   * 元数据
   */
  meta: Dict<any>
  /**
   * 模型参数配置
   */
  model_params_form: Dict<any>[]
  /**
   * 模型功能配置，如 { supports: { tool_call: true, json_schema: true, json_object: true } }
   */
  config?: Dict<any>
  resource_count: number
  create_time?: any
}
interface CreateModelRequest {
  /**
   * 模型名
   */
  name: string
  /**
   * 模型类型
   */
  model_type: string
  /**
   * 基础模型
   */
  model_name: string
  /**
   * 认证信息
   */
  credential: any
  /**
   * 供应商
   */
  provider: string
  /**
   * 模型功能配置，如 { supports: { tool_call: true, json_schema: true, json_object: true } }
   */
  config?: Dict<any>
}

interface EditModelRequest {
  /**
   * 模型名
   */
  name: string
  /**
   * 模型类型
   */
  model_type: string
  /**
   * 基础模型
   */
  model_name: string
  /**
   * 认证信息
   */
  credential: any
  /**
   * 模型功能配置，如 { supports: { tool_call: true, json_schema: true, json_object: true } }
   */
  config?: Dict<any>
}

interface BaseModel {
  /**
   * 基础模型名称
   */
  name: string
  /**
   * 基础模型描述
   */
  desc: string
  /**
   * 基础模型类型
   */
  model_type: string
}
export type {
  modelRequest,
  Provider,
  ListModelRequest,
  Model,
  BaseModel,
  CreateModelRequest,
  EditModelRequest
}
