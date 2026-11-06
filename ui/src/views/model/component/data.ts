import { modelType } from '@/enums/model'
import { t } from '@/locales'
import type { FormField } from '@/components/dynamics-form/type'
export const modelTypeList = [
  { text: t(modelType['MULTI']), value: 'MULTI' },
  { text: t(modelType['LLM']), value: 'LLM' },
  { text: t(modelType['EMBEDDING']), value: 'EMBEDDING' },
  { text: t(modelType['RERANKER']), value: 'RERANKER' },
  { text: t(modelType['STT']), value: 'STT' },
  { text: t(modelType['TTS']), value: 'TTS' },
  { text: t(modelType['IMAGE']), value: 'IMAGE' },
  { text: t(modelType['TTI']), value: 'TTI' },
  { text: t(modelType['ITV']), value: 'ITV' },
  { text: t(modelType['TTV']), value: 'TTV' },
]


export const allObj = {
  icon: '',
  provider: '',
  name: t('views.model.modelType.allModel'),
}

// 供应商页面标识 -> 多语言文案 key，未识别的标识直接展示原值
export const siteLabelKeyMap: Record<string, string> = {
  official_website: 'views.model.siteOfficialWebsite',
  model_plaza: 'views.model.siteModelPlaza',
  api_document: 'views.model.siteApiDocument',
  api_key: 'views.model.siteApiKey',
}

// label 可能是字符串，也可能是 TooltipLabel 对象
const getLabelText = (field: FormField) => {
  return typeof field.label === 'string' ? field.label : field.label?.label || ''
}

/**
 * 获取凭证表单中 API Key 输入框对应的 field
 * 各供应商字段命名不完全一致（api_key / qianfan_ak / secret_access_key ...），
 * 因此优先按标签匹配，再按字段名匹配，未匹配到时返回空字符串
 */
export const getApiKeyField = (fields: Array<FormField>) => {
  const passwordFields = (fields || []).filter((f) => f.input_type === 'PasswordInput')
  const matchedByLabel = passwordFields.find((f) => /api\s*key/i.test(getLabelText(f)))
  if (matchedByLabel) {
    return matchedByLabel.field
  }
  const matchedByName = passwordFields.find((f) =>
    /(api_?key|access_key|secret_key|(^|_)ak$)/i.test(f.field || ''),
  )
  return matchedByName?.field || ''
}

/**
 * 获取凭证表单中 API URL 输入框对应的 field
 * 各供应商字段命名不完全一致（api_base / api_url / base_url / server_url ...），
 * 因此优先按标签匹配，再按字段名匹配，未匹配到时返回空字符串
 */
export const getApiUrlField = (fields: Array<FormField>) => {
  const list = fields || []
  const matchedByLabel = list.find((f) => /api\s*(url|地址)/i.test(getLabelText(f)))
  if (matchedByLabel) {
    return matchedByLabel.field
  }
  const matchedByName = list.find(
    (f) =>
      f.input_type === 'TextInput' && /(api_?(base|url)|base_url|server_url)/i.test(f.field || ''),
  )
  return matchedByName?.field || ''
}
