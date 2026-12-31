<template>
  <NodeContainer :nodeModel="nodeModel">
    <h5 class="title-decoration-1 mb-8">{{ $t('workflow.nodeSetting') }}</h5>
    <el-card shadow="never" class="card-never" style="--el-card-padding: 12px">
      <el-form
        @submit.prevent
        :model="form_data"
        label-position="top"
        require-asterisk-position="right"
        label-width="auto"
        ref="IntentClassifyNodeFormRef"
        hide-required-asterisk
      >
        <el-form-item
          :label="$t('views.application.form.aiModel.label')"
          :prop="form_data.model_id_type === 'reference' ? 'model_id_reference' : 'model_id'"
          :rules="{
            required: form_data.model_id_type !== 'default',
            message:
              form_data.model_id_type === 'reference'
                ? $t('workflow.variable.placeholder')
                : $t('views.application.form.aiModel.placeholder'),
            trigger: 'change',
          }"
        >
          <template #label>
            <div class="flex-between w-full">
              <div>
                <span
                  >{{ $t('views.application.form.aiModel.label')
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
              @change="model_change"
              @wheel="wheel"
              :teleported="false"
              v-model="form_data.model_id"
              :placeholder="$t('views.application.form.aiModel.placeholder')"
              :options="modelOptions"
              @submitModel="getSelectModel"
              showFooter
              :model-type="'LLM'"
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
            type="LLM"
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
        <el-form-item
          :label="$t('views.application.form.prompt_template.label')"
          prop="prompt_template"
          :rules="{
            required: true,
            message: $t('views.application.form.prompt_template.requiredMessage'),
            trigger: 'blur',
          }"
        >
          <template #label>
            <div class="flex align-center">
              <div class="mr-4">
                <span
                >{{ $t('views.application.form.prompt_template.label')
                  }}<span class="color-danger">*</span></span
                >
              </div>
              <el-tooltip effect="dark" placement="right" popper-class="max-w-200">
                <template #content>{{ $t('views.application.form.prompt_template.tooltip', {
                  classification_list: '{classification_list}',
                  user_input: '{user_input}',
                  output_json: '{output_json}',
                }) }}</template>
                <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
              </el-tooltip>
            </div>
          </template>
          <MdEditorMagnify
            @wheel="wheel"
            :title="$t('views.application.form.prompt_template.label')"
            v-model="form_data.prompt_template"
            style="height: 100px"
            @submitDialog="submitTemplateDialog"
            :placeholder="`${t('workflow.PromptTemplatePlaceholder')}{{${t('workflow.nodes.startNode.label')}.question}}`"
          />
        </el-form-item>
        <el-form-item
          prop="content_list"
          :label="$t('workflow.nodes.intentNode.input.label')"
          :rules="{
            message: $t('workflow.nodes.textToSpeechNode.content.label'),
            trigger: 'change',
            required: true,
          }"
        >
          <template #label>
            <div class="flex-between">
              <div>
                <span
                  >{{ $t('workflow.nodes.intentNode.input.label')
                  }}<span class="color-danger">*</span></span
                >
              </div>
            </div>
          </template>
          <NodeCascader
            ref="nodeCascaderRef"
            :nodeModel="nodeModel"
            class="w-full"
            :placeholder="$t('workflow.nodes.textToSpeechNode.content.label')"
            v-model="form_data.content_list"
          />
        </el-form-item>
        <el-form-item :label="$t('views.application.form.historyRecord.label')">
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
        <div v-resize="resizeVisionArea" style="display: flow-root">
          <div class="flex" style="justify-content: space-between">
            {{ t('workflow.nodes.aiChatNode.vision.label') }}
            <el-switch size="small" v-model="vision" />
          </div>
          <template v-if="vision">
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
                  <span>{{ $t('workflow.nodes.imageUnderstandNode.image.label') }} </span>
                </div>
                <el-tooltip effect="dark" placement="right">
                  <template #content>
                    <div style="white-space: pre-wrap; font-family: monospace">{{ fileTooltip }}</div>
                  </template>
                  <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
                </el-tooltip>
              </div>
              <NodeCascader
                ref="imageCascaderRef"
                :nodeModel="nodeModel"
                class="w-full"
                :placeholder="$t('workflow.nodes.imageUnderstandNode.image.requiredMessage')"
                v-model="form_data.image_list"
              />
            </el-form-item>
            <el-form-item
              :rules="{
                type: 'array',
                required: false,
                message: $t('workflow.nodes.videoUnderstandNode.video.requiredMessage'),
                trigger: 'change',
              }"
            >
              <div class="flex align-center">
                <div>
                  <span>{{ $t('workflow.nodes.videoUnderstandNode.video.label') }} </span>
                </div>
                <el-tooltip effect="dark" placement="right">
                  <template #content>
                    <div style="white-space: pre-wrap; font-family: monospace">{{ fileTooltip }}</div>
                  </template>
                  <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
                </el-tooltip>
              </div>
              <NodeCascader
                ref="videoCascaderRef"
                :nodeModel="nodeModel"
                class="w-full"
                :placeholder="$t('workflow.nodes.videoUnderstandNode.video.requiredMessage')"
                v-model="form_data.video_list"
              />
            </el-form-item>
          </template>
        </div>
        <el-form-item class="mt-12">
          <template #label>
            <div class="flex-between">
              <div>
                <span
                  >{{ $t('workflow.nodes.intentNode.classify.label')
                  }}<span class="color-danger">*</span></span
                >
              </div>
              <el-button @click="addClassfiyBranch" type="primary" size="large" link>
                <AppIcon iconName="app-add-outlined" />
              </el-button>
            </div>
          </template>
          <VueDraggable
            v-bind:modelValue="form_data.branch"
            :disabled="!canDragBranch"
            handle=".intent-handle"
            :filter="BRANCH_DRAG_IGNORE_SELECTOR"
            :prevent-on-filter="false"
            :move="onDragMove"
            :animation="150"
            ghostClass="ghost"
            @end="onEnd"
            class="w-full"
          >
            <div v-for="(item, index) in form_data.branch" :key="item.id" class="mb-8">
              <el-form-item
                :prop="`branch.${index}.content`"
                :rules="{
                  message: $t('common.inputPlaceholder'),
                  trigger: 'change',
                  required: true,
                }"
              >
                <el-row :gutter="12" align="middle" :class="['w-full', { 'intent-handle': isDraggableCard(index) }]">
                  <el-col :span="2" v-if="isDraggableCard(index)">
                    <img src="@/assets/sort.svg" alt="" height="15" class="intent-sort-icon" />
                  </el-col>
                  <el-col :span="isDraggableCard(index) ? 20 : 22">
                    <el-input
                      v-model="item.content"
                      :title="item.content"
                      class="w-full"
                      :disabled="item.isOther"
                      :placeholder="$t('common.inputPlaceholder')"
                    />
                  </el-col>
                  <el-col :span="2">
                    <el-button
                      link
                      size="large"
                      v-if="!item.isOther"
                      :disabled="form_data.branch.filter((b: any) => !b.isOther).length <= 1"
                      @click="deleteClassifyBranch(item.id)"
                    >
                      <AppIcon iconName="app-delete"></AppIcon>
                    </el-button>
                  </el-col>
                </el-row>
              </el-form-item>
            </div>
          </VueDraggable>
        </el-form-item>
        <el-form-item>
          <div class="flex-between w-full">
            <div>
              <span>{{ $t('workflow.nodes.intentNode.output_reason') }}</span>
            </div>
            <div>
              <el-switch
                size="small"
                v-model="output_reason"
              />
            </div>
          </div>
        </el-form-item>
      </el-form>
    </el-card>

    <AIModeParamSettingDialog ref="AIModeParamSettingDialogRef" @refresh="refreshParam" />
  </NodeContainer>
</template>
<script setup lang="ts">
import { set, groupBy, cloneDeep } from 'lodash'
import NodeCascader from '@/workflow/common/NodeCascader.vue'
import NodeContainer from '@/workflow/common/NodeContainer.vue'
import DefaultModelDisplay from '@/workflow/common/DefaultModelDisplay.vue'
import AIModeParamSettingDialog from '@/views/application/component/AIModeParamSettingDialog.vue'
import type { FormInstance } from 'element-plus'
import { ref, computed, onMounted, inject } from 'vue'
import { isLastNode, fileTooltip } from '@/workflow/common/data'
import { t } from '@/locales'
import { useRoute } from 'vue-router'
import { randomId } from '@/utils/common'
import { loadSharedApi } from '@/utils/dynamics-api/shared-api'
import { VueDraggable } from 'vue-draggable-plus'
import { reorderBranchWithAnchor, BRANCH_DRAG_IGNORE_SELECTOR } from '@/workflow/common/branch-drag'
const getResourceDetail = inject('getResourceDetail') as any
const route = useRoute()

const {
  params: { id },
} = route as any

const apiType = computed(() => {
  if (route.path.includes('resource-management')) {
    return 'systemManage'
  } else if (route.path.includes('shared')) {
    return 'systemShare'
  } else {
    return 'workspace'
  }
})

const nodeCascaderRef = ref()
const imageCascaderRef = ref()
const videoCascaderRef = ref()
const AIModeParamSettingDialogRef = ref<InstanceType<typeof AIModeParamSettingDialog>>()

const vision = computed({
  get: () => {
    return props.nodeModel.properties.node_data.vision
  },
  set: (vision: boolean) => {
    set(props.nodeModel.properties.node_data, 'vision', vision)
  },
})

function addClassfiyBranch() {
  const list = cloneDeep(props.nodeModel.properties.node_data.branch)
  const obj = {
    id: randomId(),
    content: '',
    isOther: false,
  }
  list.splice(list.length - 1, 0, obj)
  refreshBranchAnchor(list, true)
  set(props.nodeModel.properties.node_data, 'branch', list)
  props.nodeModel.refreshBranch()
}

function deleteClassifyBranch(id: string) {
  const list = cloneDeep(props.nodeModel.properties.node_data.branch)

  const itemToDelete = list.find((item: any) => item.id === id)
  if (!itemToDelete || itemToDelete.isOther) {
    return
  }

  const commonItems = list.filter((item: any) => !item.isOther)
  if (commonItems.length <= 1) {
    return
  }
  // 删除连接线
  const delete_anchor_id = `${props.nodeModel.id}_${id}_right`
  const edgetToDelete = (props.nodeModel.outgoing?.edges || [])
    .filter((edge: any) => edge.sourceAnchorId === delete_anchor_id)
    .map((edge: any) => edge.id)

  if (edgetToDelete.length > 0) {
    props.nodeModel.graphModel.eventCenter.emit('delete_edge', edgetToDelete)
  }

  const newList = list.filter((item: any) => item.id !== id) // 删除分支

  set(props.nodeModel.properties.node_data, 'branch', newList) // 更新数据
  refreshBranchAnchor(newList, false) // 刷新锚点
}

const output_reason = computed({
  get: () => {
    return form_data.value?.output_reason
  },
  set: (val: boolean) => {
    set(props.nodeModel.properties.node_data, 'output_reason', val)
    refreshOutputFields()
  },
})

// 不输出理由时，输出参数里不展示 reason 字段（节点卡片与下游引用选择器均取自 config.fields）
function refreshOutputFields() {
  const fields = cloneDeep(props.nodeModel.properties.config?.fields || [])
  const hasReason = fields.some((field: any) => field.value === 'reason')
  if (output_reason.value && !hasReason) {
    fields.push({ label: t('common.reason'), value: 'reason' })
  }
  const nextFields = output_reason.value
    ? fields
    : fields.filter((field: any) => field.value !== 'reason')
  set(props.nodeModel.properties.config, 'fields', nextFields)
  props.nodeModel.clear_next_node_field(false)
}

function refreshBranchAnchor(list: Array<any>, is_add: boolean) {
  const branch_condition_list = cloneDeep(
    props.nodeModel.properties.branch_condition_list
      ? props.nodeModel.properties.branch_condition_list
      : [],
  )

  const new_branch_condition_list = list
    .map((item, index) => {
      const exist = branch_condition_list.find((b: any) => b.id === item.id)
      if (exist) {
        return { index: index, height: exist.height, id: item.id }
      } else {
        if (is_add) {
          return { index: index, height: 12, id: item.id }
        }
      }
    })
    .filter((item) => item)

  set(props.nodeModel.properties, 'branch_condition_list', new_branch_condition_list)
  props.nodeModel.refreshBranch()
}

const resizeBranch = (wh: any, row: any, index: number) => {
  const branch_condition_list = cloneDeep(
    props.nodeModel.properties.branch_condition_list
      ? props.nodeModel.properties.branch_condition_list
      : [],
  )
  const currentItem = branch_condition_list.find((item: any) => item.id === row.id)
  if (currentItem?.height === wh.height && currentItem?.index === index) {
    return
  }
  const new_branch_condition_list = branch_condition_list.map((item: any) => {
    if (item.id === row.id) {
      return {
        ...item,
        height: wh.height, //该分支高度
        index: index,
      }
    }
    return item
  })
  set(props.nodeModel.properties, 'branch_condition_list', new_branch_condition_list)
  refreshBranchAnchor(props.nodeModel.properties.node_data.branch, true)
}

// 视觉功能区上移到“输入”下方后，会整体抬高右侧分支锚点，
// 用 ResizeObserver 实测其渲染高度并写入 properties.vision_height，供 getDefaultAnchor 计算锚点偏移；
// 视觉开/关（以及折叠态隐藏）导致高度变化时都会重新触发，从而得到不同的锚点坐标
function resizeVisionArea(wh: any) {
  if (props.nodeModel.properties.vision_height === wh.height) {
    return
  }
  set(props.nodeModel.properties, 'vision_height', wh.height)
  props.nodeModel.refreshBranch()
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

const model_change = (model_id?: string) => {
  if (model_id) {
    AIModeParamSettingDialogRef.value?.reset_default(model_id, id)
  } else {
    refreshParam({})
  }
}

const default_prompt_template = t('workflow.nodes.intentNode.default_prompt_template', {
  classification_list: '{classification_list}',
  user_input: '{user_input}',
  output_json: '{output_json}',
})

const form = {
  model_id: '',
  model_id_type: 'default',
  model_id_reference: [],
  prompt_template: default_prompt_template,
  branch: [
    {
      id: randomId(),
      content: '',
      isOther: false,
    },
    {
      id: randomId(),
      content: t('common.other'),
      isOther: true,
    },
  ],
  dialogue_number: 1,
  content_list: [],
  output_reason: true,
}

function refreshParam(data: any) {
  set(props.nodeModel.properties.node_data, 'model_params_setting', data)
}

function submitTemplateDialog(val: string) {
  set(props.nodeModel.properties.node_data, 'prompt_template', val)
}

const openAIParamSettingDialog = (modelId: string) => {
  if (modelId) {
    AIModeParamSettingDialogRef.value?.open(modelId, id, form_data.value.model_params_setting)
  }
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
      if (!props.nodeModel.properties.node_data.prompt_template) {
        set(props.nodeModel.properties.node_data, 'prompt_template', default_prompt_template)
      }
      if (props.nodeModel.properties.node_data.output_reason == null) {
        set(props.nodeModel.properties.node_data, 'output_reason', true)
      }
      return props.nodeModel.properties.node_data
    } else {
      set(props.nodeModel.properties, 'node_data', form)
      refreshBranchAnchor(form.branch, true)
    }
    return props.nodeModel.properties.node_data
  },
  set: (value) => {
    set(props.nodeModel.properties, 'node_data', value)
  },
})
const props = defineProps<{ nodeModel: any }>()

const IntentClassifyNodeFormRef = ref<FormInstance>()
const modelOptions = ref<any>(null)
const modelCascaderRef = ref()

const validate = () => {
  return Promise.all([
    nodeCascaderRef.value ? nodeCascaderRef.value.validate() : Promise.resolve(''),
    modelCascaderRef.value ? modelCascaderRef.value.validate() : Promise.resolve(''),
    vision.value && imageCascaderRef.value
      ? imageCascaderRef.value.validate()
      : Promise.resolve(''),
    IntentClassifyNodeFormRef.value?.validate(),
  ])
    .then(() => {
      if (
        form_data.value.branch.length !=
        new Set(form_data.value.branch.map((item: any) => item.content)).size
      ) {
        throw t('workflow.nodes.intentNode.error2')
      }
    })
    .catch((err: any) => {
      return Promise.reject({ node: props.nodeModel, errMessage: err })
    })
}

const resource = getResourceDetail()
function getSelectModel() {
  const obj =
    apiType.value === 'systemManage'
      ? {
          model_type: 'LLM',
          workspace_id: resource.value?.workspace_id,
        }
      : {
          model_type: 'LLM',
        }
  loadSharedApi({ type: 'model', systemType: apiType.value })
    .getSelectModelList(obj)
    .then((res: any) => {
      modelOptions.value = groupBy(res?.data, 'provider')
    })
}

// “其他”为固定兜底分支，拖拽图标仅在非“其他”意图 >= 2 个时显示
const canDragBranch = computed(() => form_data.value.branch.filter((b: any) => !b.isOther).length > 1)
// 当前项是否可拖拽：可排序且非“其他”兜底分支
const isDraggableCard = (index: number) => {
  return canDragBranch.value && !form_data.value.branch[index].isOther
}
// 不允许将意图拖到“其他”兜底分支位置
const onDragMove = (evt: any) => {
  return !form_data.value.branch[evt.relatedIndex]?.isOther
}
function onEnd(event?: any) {
  // 拖拽排序：整条意图分支（内容 + 锚点）一起移动，“其他”兜底不动（公共逻辑复用）
  reorderBranchWithAnchor(props.nodeModel, event?.oldIndex, event?.newIndex)
}

onMounted(() => {
  getSelectModel()
  refreshOutputFields()
  if (typeof props.nodeModel.properties.node_data?.is_result === 'undefined') {
    if (isLastNode(props.nodeModel)) {
      set(props.nodeModel.properties.node_data, 'is_result', true)
    }
  }
  set(props.nodeModel, 'validate', validate)
})
</script>
<style lang="scss" scoped>
.intent-handle {
  cursor: pointer;
}
</style>
