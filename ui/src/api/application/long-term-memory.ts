import { Result } from '@/request/Result'
import { get, put, del, post } from '@/request/index'
import type { pageRequest } from '@/api/type/common'
import { type Ref } from 'vue'
import useStore from '@/stores'

const prefix: any = { _value: '/workspace/' }
Object.defineProperty(prefix, 'value', {
  get: function () {
    const { user } = useStore()
    return this._value + user.getWorkspaceId() + '/application'
  },
})

/**
 * 分页获取当前智能体下的长期记忆数据
 * @param application_id 智能体id
 * @param page           分页参数
 * @param param          { chat_user_id }
 */
const getLongTermMemoryPage: (
  application_id: string,
  page: pageRequest,
  param?: any,
  loading?: Ref<boolean>,
) => Promise<Result<any>> = (application_id, page, param, loading) => {
  return get(
    `${prefix.value}/${application_id}/long_term_memory/${page.current_page}/${page.page_size}`,
    param,
    loading,
  )
}

/**
 * 修改长期记忆内容
 * @param application_id 智能体id
 * @param memory_id      长期记忆id
 * @param data           { memory }
 */
const putLongTermMemory: (
  application_id: string,
  memory_id: string,
  data: any,
  loading?: Ref<boolean>,
) => Promise<Result<any>> = (application_id, memory_id, data, loading) => {
  return put(`${prefix.value}/${application_id}/long_term_memory/${memory_id}`, data, undefined, loading)
}

/**
 * 删除长期记忆
 * @param application_id 智能体id
 * @param memory_id      长期记忆id
 */
const delLongTermMemory: (
  application_id: string,
  memory_id: string,
  loading?: Ref<boolean>,
) => Promise<Result<any>> = (application_id, memory_id, loading) => {
  return del(`${prefix.value}/${application_id}/long_term_memory/${memory_id}`, undefined, {}, loading)
}

/**
 * 获取当前智能体下的对话用户列表（含是否已有长期记忆）
 * @param application_id 智能体id
 */
const getChatUserList: (
  application_id: string,
  loading?: Ref<boolean>,
) => Promise<Result<any>> = (application_id, loading) => {
  return get(`${prefix.value}/${application_id}/long_term_memory/chat_user`, undefined, loading)
}

/**
 * 添加长期记忆
 * @param application_id 智能体id
 * @param data           { chat_user_id, memory }
 */
const postLongTermMemory: (
  application_id: string,
  data: any,
  loading?: Ref<boolean>,
) => Promise<Result<any>> = (application_id, data, loading) => {
  return post(`${prefix.value}/${application_id}/long_term_memory`, data, undefined, loading)
}

export default {
  getLongTermMemoryPage,
  putLongTermMemory,
  delLongTermMemory,
  getChatUserList,
  postLongTermMemory,
}
