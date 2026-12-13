<template>
  <NodeContainer :node-model="nodeModel">
    <h5 class="title-decoration-1 mb-8">{{ $t('workflow.nodeSetting') }}</h5>
    <el-card shadow="never" class="card-never">
      <el-form
        @submit.prevent
        :model="form_data"
        label-position="top"
        require-asterisk-position="right"
        label-width="auto"
        ref="aiChatNodeFormRef"
        hide-required-asterisk
      >
        <el-form-item
          :label="$t('workflow.nodes.imageUnderstandNode.model.label')"
          :prop="form_data.model_id_type === 'reference' ? 'model_id_reference' : 'model_id'"
          :rules="{
            required: form_data.model_id_type !== 'default',
            message:
              form_data.model_id_type === 'reference'
                ? $t('workflow.variable.placeholder')
                : $t('workflow.nodes.imageUnderstandNode.model.requiredMessage'),
            trigger: 'change',
          }"
        >
          <template #label>
            <div class="flex-between w-full">
              <div>
                <span
                  >{{ t('workflow.nodes.imageUnderstandNode.model.label')
                  }}<span class="color-danger">*</span></span
                >
              </div>
              <el-select
                v-model="form_data.model_id_type"
                :teleported="false"
                size="small"
                style="width: 85px"
                @change="form_data.model_id_reference = []"
              >
                <el-option :label="$t('dynamicsForm.ModelConstructor.defaultModel')" value="default" />
                <el-option :label="$t('workflow.variable.Referencing')" value="reference" />
                <el-option :label="$t('common.custom')" value="custom" />
              </el-select>
            </div>
          </template>
          <div class="flex-between w-full" v-if="form_data.model_id_type === 'custom'">
            <ModelSelect
              @wheel="wheel"
              :teleported="false"
              v-model="form_data.model_id"
              :placeholder="$t('workflow.nodes.imageUnderstandNode.model.requiredMessage')"
              :options="modelOptions"
              @submitModel="getSelectModel"
              showFooter
              :model-type="'IMAGE'"
            ></ModelSelect>
            <div class="ml-8">
              <el-button
                :disabled="!form_data.model_id"
                @click="openAIParamSettingDialog(form_data.model_id)"
                @refreshForm="refreshParam"
              >
                <el-icon>
                  <Operation />
                </el-icon>
              </el-button>
            </div>
          </div>
          <DefaultModelDisplay
            v-else-if="form_data.model_id_type === 'default'"
            type="IMAGE"
            :options="modelOptions"
          />
          <NodeCascader
            v-else
            ref="modelCascaderRef"
            :nodeModel="nodeModel"
            class="w-full"
            :placeholder="$t('workflow.variable.placeholder')"
            v-model="form_data.model_id_reference"
          />
        </el-form-item>

        <el-form-item>
          <template #label>
            <div class="flex-between">
              <div class="flex align-center">
                <span>{{ $t('views.application.form.roleSettings.label') }}</span>
                <el-tooltip
                  effect="dark"
                  :content="$t('views.application.form.roleSettings.tooltip')"
                  placement="right"
                >
                  <AppIcon iconName="app-warning" class="app-warning-icon ml-4"></AppIcon>
                </el-tooltip>
              </div>
              <el-button
                type="primary"
                link
                @click="openGeneratePromptDialog(form_data.model_id)"
                :disabled="!form_data.model_id"
              >
                <AppIcon iconName="app-generate-star"></AppIcon>
              </el-button>
            </div>
          </template>
          <MdEditorMagnify
            :title="$t('views.application.form.roleSettings.label')"
            v-model="form_data.system"
            style="height: 100px"
            @submitDialog="submitSystemDialog"
            :placeholder="`${t('workflow.SystemPromptPlaceholder')}{{${t('workflow.nodes.startNode.label')}.question}}`"
          />
        </el-form-item>
        <el-form-item
          :label="$t('views.application.form.prompt.label')"
          prop="prompt"
          :rules="{
            required: true,
            message: $t('views.application.form.prompt.requiredMessage'),
            trigger: 'blur',
          }"
        >
          <template #label>
            <div class="flex align-center">
              <div class="mr-4">
                <span
                  >{{ $t('views.application.form.prompt.label')
                  }}<span class="color-danger">*</span></span
                >
              </div>
              <el-tooltip effect="dark" placement="right" popper-class="max-w-200">
                <template #content>{{ $t('views.application.form.prompt.tooltip') }}</template>
                <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
              </el-tooltip>
            </div>
          </template>
          <MdEditorMagnify
            @wheel="wheel"
            :title="$t('views.application.form.prompt.label')"
            v-model="form_data.prompt"
            style="height: 150px"
            @submitDialog="submitDialog"
            :placeholder="`${t('workflow.UserPromptPlaceholder')}{{${t('workflow.nodes.startNode.label')}.question}}`"
          />
        </el-form-item>
        <el-form-item
          v-if="
            [
              WorkflowMode.Application,
              WorkflowMode.ApplicationLoop,
              WorkflowMode.Tool,
              WorkflowMode.ToolLoop,
            ].includes(workflowMode)
          "
        >
          <template #label>
            <div class="flex-between">
              <div>{{ $t('views.application.form.historyRecord.label') }}</div>
              <el-select
                v-model="form_data.dialogue_type"
                type="small"
                style="width: 100px"
                :teleported="false"
              >
                <el-option :label="$t('workflow.node')" value="NODE" />
                <el-option :label="$t('workflow.workflow')" value="WORKFLOW" />
              </el-select>
            </div>
          </template>
          <el-input-number
            v-model="form_data.dialogue_number"
            :min="0"
            :value-on-clear="0"
            controls-position="right"
            class="w-full"
            :step="1"
            :step-strictly="true"
          />
        </el-form-item>
        <el-form-item
          :rules="{
            type: 'array',
            required: true,
            message: $t('workflow.nodes.imageUnderstandNode.image.requiredMessage'),
            trigger: 'change',
          }"
        >
          <div class="flex align-center">
            <div>
              <span
                >{{ $t('workflow.nodes.imageUnderstandNode.image.label')
                }}<span class="color-danger">*</span></span
              >
            </div>
            <el-tooltip effect="dark" placement="right">
              <template #content>
                <div style="white-space: pre-wrap; font-family: monospace">{{ fileTooltip }}</div>
              </template>
              <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
            </el-tooltip>
          </div>
          <NodeCascader
            ref="nodeCascaderRef"
            :nodeModel="nodeModel"
            class="w-full"
            :placeholder="$t('workflow.nodes.imageUnderstandNode.image.requiredMessage')"
            v-model="form_data.image_list"
          />
        </el-form-item>
        <!-- 结构化输出：仅当所选模型支持 json_schema/json_object 任一时展示 -->
        <el-form-item v-if="structured_output_options.length > 0">
          <template #label>
            <div class="flex align-center">
              <div class="mr-4">
                <span>{{ $t('workflow.nodes.aiChatNode.structuredOutput.label') }}</span>
              </div>
              <el-tooltip effect="dark" placement="right" popper-class="max-w-220">
                <template #content>
                  {{ $t('workflow.nodes.aiChatNode.structuredOutput.tooltip') }}
                </template>
                <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
              </el-tooltip>
            </div>
          </template>
          <el-select
            v-model="response_format_type"
            :teleported="false"
            class="w-full"
            @wheel="wheel"
          >
            <el-option
              :label="$t('workflow.nodes.aiChatNode.structuredOutput.none')"
              value="none"
            />
            <el-option
              v-for="opt in structured_output_options"
              :key="opt"
              :label="opt === 'json_schema' ? 'JSON Schema' : 'JSON Object'"
              :value="opt"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          v-if="response_format_type === 'json_schema'"
          :label="$t('workflow.nodes.aiChatNode.structuredOutput.schemaLabel')"
        >
          <JsonInput
            v-model="form_data.response_format_schema"
            :title="$t('workflow.nodes.aiChatNode.structuredOutput.schemaLabel')"
            text-mode
          />
        </el-form-item>
        <el-form-item @click.prevent>
          <template #label>
            <div class="flex-between w-full">
              <div>
                <span>{{ $t('views.application.form.reasoningContent.label') }}</span>
              </div>
              <div>
                <el-button
                  type="primary"
                  link
                  @click="openReasoningParamSettingDialog"
                  @refreshForm="refreshParam"
                  class="mr-4"
                  v-if="form_data.model_setting.reasoning_content_enable"
                >
                  <AppIcon iconName="app-setting"></AppIcon>
                </el-button>
                <el-switch
                  size="small"
                  v-model="form_data.model_setting.reasoning_content_enable"
                />
              </div>
            </div>
          </template>
        </el-form-item>
        <el-form-item
          :label="$t('workflow.nodes.aiChatNode.returnContent.label')"
          @click.prevent
          v-if="
            [
              WorkflowMode.Application,
              WorkflowMode.ApplicationLoop,
              WorkflowMode.Tool,
              WorkflowMode.ToolLoop,
            ].includes(workflowMode)
          "
        >
          <template #label>
            <div class="flex align-center">
              <div class="mr-4">
                <span>{{ $t('workflow.nodes.aiChatNode.returnContent.label') }}</span>
              </div>
              <el-tooltip effect="dark" placement="right" popper-class="max-w-200">
                <template #content>
                  {{ $t('workflow.nodes.aiChatNode.returnContent.tooltip') }}
                </template>
                <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
              </el-tooltip>
            </div>
          </template>
          <el-switch size="small" v-model="form_data.is_result" />
        </el-form-item>
      </el-form>
    </el-card>
    <AIModeParamSettingDialog ref="AIModeParamSettingDialogRef" @refresh="refreshParam" />
    <ReasoningParamSettingDialog
      ref="ReasoningParamSettingDialogRef"
      @refresh="submitReasoningDialog"
    />
    <GeneratePromptDialog @replace="replace" ref="GeneratePromptDialogRef" />
  </NodeContainer>
</template>

<script setup lang="ts">
import NodeContainer from '@/workflow/common/NodeContainer.vue'
import DefaultModelDisplay from '@/workflow/common/DefaultModelDisplay.vue'
import { computed, onMounted, ref, inject, watch } from 'vue'
import { cloneDeep, groupBy, set } from 'lodash'
import NodeCascader from '@/workflow/common/NodeCascader.vue'
import type { FormInstance } from 'element-plus'
import AIModeParamSettingDialog from '@/views/application/component/AIModeParamSettingDialog.vue'
import { t } from '@/locales'
import { useRoute } from 'vue-router'
import { loadSharedApi } from '@/utils/dynamics-api/shared-api'
import GeneratePromptDialog from '@/views/application/component/GeneratePromptDialog.vue'
import { WorkflowMode } from '@/enums/application'
import ReasoningParamSettingDialog from '@/views/application/component/ReasoningParamSettingDialog.vue'
import { fileTooltip } from '@/workflow/common/data.ts'
import JsonInput from '@/components/dynamics-form/items/JsonInput.vue'
import { default_json_schema_template } from '@/workflow/common/json-schema-template'

const workflowMode = (inject('workflowMode') as WorkflowMode) || WorkflowMode.Application
const getResourceDetail = inject('getResourceDetail') as any
const route = useRoute()
const ReasoningParamSettingDialogRef = ref<InstanceType<typeof ReasoningParamSettingDialog>>()
const openReasoningParamSettingDialog = () => {
  ReasoningParamSettingDialogRef.value?.open(form_data.value.model_setting)
}
const {
  params: { id },
} = route as any
const defaultModelId = computed(() => {
  return getResourceDetail?.()?.value?.default_model_setting?.['IMAGE']?.model_id || ''
})

const apiType = computed(() => {
  if (route.path.includes('resource-management')) {
    return 'systemManage'
  } else if (route.path.includes('shared')) {
    return 'systemShare'
  } else {
    return 'workspace'
  }
})

const props = defineProps<{ nodeModel: any }>()
const modelOptions = ref<any>(null)
const AIModeParamSettingDialogRef = ref<InstanceType<typeof AIModeParamSettingDialog>>()

const aiChatNodeFormRef = ref<FormInstance>()
const nodeCascaderRef = ref()
const modelCascaderRef = ref()

const validate = () => {
  return Promise.all([
    nodeCascaderRef.value ? nodeCascaderRef.value.validate() : Promise.resolve(''),
    modelCascaderRef.value ? modelCascaderRef.value.validate() : Promise.resolve(''),
    aiChatNodeFormRef.value?.validate(),
  ]).catch((err: any) => {
    return Promise.reject({ node: props.nodeModel, errMessage: err })
  })
}

const wheel = (e: any) => {
  if (e.ctrlKey === true) {
    e.preventDefault()
    return true
  } else {
    e.stopPropagation()
    return true
  }
}

const defaultPrompt = `{{${t('workflow.nodes.startNode.label')}.question}}`

const form = {
  model_id: '',
  model_id_type: 'default',
  model_id_reference: [],
  system: '',
  prompt: defaultPrompt,
  dialogue_number: 0,
  dialogue_type: 'NODE',
  is_result: true,
  temperature: null,
  max_tokens: null,
  image_list: ['start-node', 'image'],
  response_format_type: 'none',
  response_format_schema: '',
  model_setting: {
    reasoning_content_start: '<think>',
    reasoning_content_end: '</think>',
    reasoning_content_enable: false,
  },
}

const form_data = computed({
  get: () => {
    if (props.nodeModel.properties.node_data) {
      if (!props.nodeModel.properties.node_data.model_id_type) {
        set(props.nodeModel.properties.node_data, 'model_id_type', 'custom')
      }
      if (!props.nodeModel.properties.node_data.model_id_reference) {
        set(props.nodeModel.properties.node_data, 'model_id_reference', [])
      }
      if (!props.nodeModel.properties.node_data.response_format_type) {
        set(props.nodeModel.properties.node_data, 'response_format_type', 'none')
      }
      if (!props.nodeModel.properties.node_data.model_setting) {
        set(props.nodeModel.properties.node_data, 'model_setting', {
          reasoning_content_start: '<think>',
          reasoning_content_end: '</think>',
          reasoning_content_enable: false,
        })
      }
      return props.nodeModel.properties.node_data
    } else {
      set(props.nodeModel.properties, 'node_data', form)
    }
    return props.nodeModel.properties.node_data
  },
  set: (value) => {
    set(props.nodeModel.properties, 'node_data', value)
  },
})

const resource = getResourceDetail()

function getSelectModel() {
  const obj =
    apiType.value === 'systemManage'
      ? {
          model_type: 'IMAGE',
          workspace_id: resource.value?.workspace_id,
        }
      : {
          model_type: 'IMAGE',
        }
  loadSharedApi({ type: 'model', systemType: apiType.value })
    .getSelectModelList(obj)
    .then((res: any) => {
      modelOptions.value = groupBy(res?.data, 'provider')
    })
}

function submitReasoningDialog(val: any) {
  let model_setting = cloneDeep(props.nodeModel.properties.node_data.model_setting)
  model_setting = {
    ...model_setting,
    ...val,
  }

  set(props.nodeModel.properties.node_data, 'model_setting', model_setting)
}

function submitSystemDialog(val: string) {
  set(props.nodeModel.properties.node_data, 'system', val)
}

function submitDialog(val: string) {
  set(props.nodeModel.properties.node_data, 'prompt', val)
}

const openAIParamSettingDialog = (modelId: string) => {
  if (modelId) {
    AIModeParamSettingDialogRef.value?.open(modelId, id, form_data.value.model_params_setting)
  }
}

function refreshParam(data: any) {
  set(props.nodeModel.properties.node_data, 'model_params_setting', data)
}

const GeneratePromptDialogRef = ref<InstanceType<typeof GeneratePromptDialog>>()
const openGeneratePromptDialog = (modelId: string) => {
  if (modelId) {
    GeneratePromptDialogRef.value?.open(modelId, id)
  }
}
const replace = (v: any) => {
  set(props.nodeModel.properties.node_data, 'system', v)
}

onMounted(() => {
  getSelectModel()

  set(props.nodeModel, 'validate', validate)
})

// 当前选中的模型 id：default 用视觉默认模型，reference 无法在前端确定，custom 用节点选择的模型
const current_model_id = computed(() => {
  if (form_data.value.model_id_type === 'default') {
    return defaultModelId.value
  }
  if (form_data.value.model_id_type === 'reference') {
    return ''
  }
  return form_data.value.model_id
})

// 读取当前选中模型的 config.supports.<feature>：与后端 model_supports_feature 语义一致——
// 缺省一律按支持处理，仅显式配置为 false 才不支持；无法确定模型时按支持处理（后端仍会门控）
const supports_feature = (feature: string) => {
  if (form_data.value.model_id_type === 'reference') {
    return true
  }
  const model_id = current_model_id.value
  if (!model_id) {
    return true
  }
  const options = modelOptions.value || {}
  const all: any[] = Array.isArray(options) ? options : Object.values(options).flat()
  const model = all.find((m: any) => m?.id === model_id)
  if (!model) {
    return true
  }
  const config = model.config && typeof model.config === 'object' ? model.config : {}
  const supports = config.supports && typeof config.supports === 'object' ? config.supports : {}
  const value = feature in supports ? supports[feature] : true
  if (typeof value === 'string') {
    return value.trim().toLowerCase() !== 'false'
  }
  return !!value
}

// 模型支持的结构化输出方式（json_schema 在前），两种都不支持时隐藏配置项
const structured_output_options = computed(() => {
  const options: string[] = []
  if (supports_feature('json_schema')) {
    options.push('json_schema')
  }
  if (supports_feature('json_object')) {
    options.push('json_object')
  }
  return options
})

// 结构化输出方式用组件本地 ref 再同步回 node_data：LogicFlow 节点的 properties 不走
// Vue 响应式通道时，直接 v-model 到 node_data 无法触发下方 schema 输入框的联动渲染
const response_format_type = ref<string>(form_data.value.response_format_type || 'none')
// 判断 schema 是否未填写（空对象/空文本/缺失）
const is_schema_empty = (schema: any) =>
  !schema ||
  (typeof schema === 'object' && Object.keys(schema).length === 0) ||
  (typeof schema === 'string' && !schema.trim())
// 选择 json_schema 且输入框为空时，预填默认模板便于用户在此基础上修改
const ensure_schema_template = () => {
  if (
    response_format_type.value === 'json_schema' &&
    is_schema_empty(props.nodeModel.properties.node_data?.response_format_schema)
  ) {
    set(
      props.nodeModel.properties.node_data,
      'response_format_schema',
      default_json_schema_template(),
    )
  }
}
watch(response_format_type, (val) => {
  set(props.nodeModel.properties.node_data, 'response_format_type', val)
  ensure_schema_template()
})
// 已保存节点重新打开时，json_schema 模式下同样补齐空模板
ensure_schema_template()
watch(
  () => props.nodeModel.properties.node_data?.response_format_type,
  (val) => {
    const next = val || 'none'
    if (next !== response_format_type.value) {
      response_format_type.value = next
    }
  },
)

// 切换模型后，若已选的结构化方式不再被支持，重置为不启用
watch(structured_output_options, (options) => {
  const type = response_format_type.value
  if (type && type !== 'none' && !options.includes(type)) {
    response_format_type.value = 'none'
  }
})
</script>

<style scoped lang="scss"></style>
