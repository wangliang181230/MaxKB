<template>
  <el-drawer
    v-model="drawer"
    direction="rtl"
    :before-close="close"
    :destroy-on-close="true"
    size="1000px"
  >
    <template #header>
      <div class="flex align-center" style="margin-left: -8px; position: relative; width: 100%">
        <el-button class="cursor mr-4" link @click.prevent="close">
          <el-icon :size="20">
            <Back />
          </el-icon>
        </el-button>
        <h4>{{ $t('common.debug') }}</h4>
        <div
          class="flex align-center"
          style="position: absolute; left: 50%; transform: translateX(-50%)"
        >
          <DebugHistorySelect
            ref="historySelectRef"
            :preview-builder="buildPayloadPairs"
            :detail-builder="buildDetailSections"
            @apply="applyHistoryPayload"
          />
        </div>
      </div>
    </template>
    <h4 class="title-decoration-1 mb-16" v-if="userInputFieldList.length > 0">
      {{ $t('common.param.inputParam') }}
    </h4>
    <el-form
      v-if="userInputFieldList.length > 0"
      ref="formRef"
      :model="userInputForm"
      label-position="top"
      require-asterisk-position="right"
      hide-required-asterisk
      @submit.prevent
    >
      <template v-for="(item, index) in userInputFieldList" :key="index">
        <el-form-item
          :label="item.label"
          :prop="item.field"
          :rules="{
            required: item.is_required,
            message: $t('views.tool.form.param.inputPlaceholder'),
            trigger: 'blur',
          }"
        >
          <template #label>
            <div class="flex">
              <span
                >{{ item.label }} <span class="color-danger" v-if="item.is_required">*</span></span
              >
              <el-tag type="info" class="info-tag ml-4">{{ item.type }}</el-tag>
            </div>
          </template>
          <el-input
            v-if="['string'].includes(item.type)"
            v-model="userInputForm[item.field]"
            :placeholder="$t('views.tool.form.param.inputPlaceholder')"
          />
          <JsonInput
            v-if="['array', 'dict'].includes(item.type)"
            :key="`${item.field}-${formApplyVersion}`"
            v-model="userInputForm[item.field]"
          />
          <el-input-number
            v-if="['int', 'float'].includes(item.type)"
            v-model="userInputForm[item.field]"
          />
          <el-switch
            v-if="['boolean'].includes(item.type)"
            v-model="userInputForm[item.field]"
            :active-value="true"
            :inactive-value="false"
          />
        </el-form-item>
      </template>
    </el-form>
    <template #footer>
      <el-button @click="close">{{ $t('common.cancel') }}</el-button>
      <el-button type="primary" @click="run"> {{ $t('views.tool.form.debug.run') }}</el-button>
    </template>
    <ResultDrawer @close="closeResult" :key="index" ref="ToolResultDrawerRef" />
  </el-drawer>
</template>
<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { loadSharedApi } from '@/utils/dynamics-api/shared-api'
import JsonInput from '@/components/dynamics-form/items/JsonInput.vue'
import { type FormInstance } from 'element-plus'
import ResultDrawer from './ResultDrawer.vue'
import DebugHistorySelect from '@/components/debug-history-select/index.vue'
import { isDebugValueEmpty } from '@/utils/tool-debug-history'
import { t } from '@/locales'
import { number } from 'echarts'
const index = ref<number>(0)
const route = useRoute()
const {
  params: { folderId },
  /*
  folderId 可以区分 resource-management shared还是 workspace
  */
} = route as any
const isShared = computed(() => {
  return folderId === 'share'
})
const apiType = computed(() => {
  if (route.path.includes('shared')) {
    return 'systemShare'
  } else if (route.path.includes('resource-management')) {
    return 'systemManage'
  } else if (route.path.includes('share/')) {
    return 'workspaceShare'
  } else {
    return 'workspace'
  }
})

const toolDetail = ref<any>(null)
const userInputFieldList = computed(() => {
  return (
    toolDetail.value?.work_flow?.nodes?.find((node: any) => node.id === 'tool-base-node')
      ?.properties?.user_input_field_list || []
  )
})
const closeResult = () => {
  index.value++
}
function getDetail(toolId: string) {
  loadSharedApi({ type: 'tool', isShared: isShared.value, systemType: apiType.value })
    .getToolById(toolId)
    .then((res: any) => {
      toolDetail.value = res.data
    })
}

const formRef = ref<FormInstance>()
const userInputForm = ref<any>({})
const ToolResultDrawerRef = ref()

// 调试参数历史：缓存与选择 UI 由 DebugHistorySelect 组件统一管理
const historySelectRef = ref()

const buildPayloadPairs = (payload: any) =>
  Object.entries(payload?.values || {}).map(([name, value]) => ({ name, value }))

const buildDetailSections = (payload: any) => [
  { title: t('common.param.inputParam'), pairs: buildPayloadPairs(payload) },
]

// 回填版本号：历史应用后强制重建 JsonInput，避免其内部键入缓存 / Codemirror 外部更新不同步导致 array、dict 字段不刷新
const formApplyVersion = ref(0)

const applyHistoryPayload = (payload: any) => {
  userInputForm.value = { ...(payload?.values || {}) }
  formApplyVersion.value++
}

const run = () => {
  if (userInputFieldList.value.length === 0) {
    ToolResultDrawerRef.value?.open(toolDetail.value.id, userInputForm.value)
  } else {
    formRef.value?.validate((valid: boolean) => {
      if (!valid) return
      // 参数值为空的不记录到历史记录中
      const historyValues = Object.fromEntries(
        Object.entries({ ...userInputForm.value }).filter(([, value]) => !isDebugValueEmpty(value)),
      )
      if (Object.keys(historyValues).length > 0) {
        historySelectRef.value?.save({ values: historyValues })
      }
      ToolResultDrawerRef.value?.open(toolDetail.value.id, userInputForm.value)
    })
  }
}

const drawer = ref<boolean>(false)
const open = (toolId: any) => {
  getDetail(toolId)
  drawer.value = true
  nextTick(() => {
    // 组件挂载后加载历史并默认回填最近一条
    historySelectRef.value?.init(String(toolId))
  })
}
const close = () => {
  drawer.value = false
  toolDetail.value = null
  userInputForm.value = {}
}
defineExpose({ open, close })
</script>
<style lang="scss" scoped></style>
