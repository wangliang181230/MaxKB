// 结构化输出 json_schema 模式的默认模板：选择 json_schema 且输入框为空时预填，
// 便于用户在此基础上修改字段。name/description 等文案全部走国际化，需在调用时按当前
// 语言生成，因此改为函数形式返回。以字符串形式保存，保留重复的 xxx 占位键与演示层级
// （对象字面量会合并重复键），JsonInput 支持直接展示 JSON 文本。
import { t } from '@/locales'

export const default_json_schema_template = () => `{
    "name": "${t('workflow.jsonSchemaTemplate.name')}",
    "description": "${t('workflow.jsonSchemaTemplate.description')}",
    "strict": true,
    "schema": {
        "type": "object",
        "description": "${t('workflow.jsonSchemaTemplate.schemaDescription')}",
        "properties": {
            "field_str": {
                "type": "string",
                "description": "${t('workflow.jsonSchemaTemplate.fieldStr')}"
            },
            "field_number": {
                "type": "number",
                "description": "${t('workflow.jsonSchemaTemplate.fieldNumber')}"
            },
            "field_integer": {
                "type": "integer",
                "description": "${t('workflow.jsonSchemaTemplate.fieldInteger')}"
            },
            "field_boolean": {
                "type": "boolean",
                "description": "${t('workflow.jsonSchemaTemplate.fieldBoolean')}"
            },
            "field_object1": {
                "type": "object",
                "description": "${t('workflow.jsonSchemaTemplate.fieldObject1')}",
                "properties": {
                },
                "required": [
                ],
                "additionalProperties": false
            },
            "field_object2": {
                "type": "object",
                "description": "${t('workflow.jsonSchemaTemplate.fieldObject2')}",
                "additionalProperties": true
            },
            "field_object3": {
                "type": "object",
                "description": "${t('workflow.jsonSchemaTemplate.fieldObject3')}",
                "additionalProperties": { "type": "number" }
            },
            "field_array": {
                "type": "array",
                "description": "${t('workflow.jsonSchemaTemplate.fieldArray')}",
                "items": {
                    "type": "object",
                    "description": "${t('workflow.jsonSchemaTemplate.arrayItem')}",
                    "properties": {
                    },
                    "required": [
                    ],
                    "additionalProperties": false
                }
            }
        },
        "required": [
            "field_str"
        ],
        "additionalProperties": false
    }
}`
