<template>
  <el-dialog
    v-model="dialogVisible"
    width="600px"
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    :destroy-on-close="true"
    :before-close="close"
    append-to-body
  >
    <template #header>
      <el-breadcrumb separator=">">
        <el-breadcrumb-item>
          <span @click="toSelectProvider" class="select-provider">
            {{ $t('views.model.providerPlaceholder') }}
          </span>
        </el-breadcrumb-item>
        <el-breadcrumb-item
          ><span class="active-breadcrumb">{{
            `${$t('common.add')} ${providerValue?.name}`
          }}</span></el-breadcrumb-item
        >
      </el-breadcrumb>
    </template>
    <el-tabs v-model="activeName">
      <el-tab-pane :label="$t('views.model.modelForm.title.baseInfo')" name="base-info">
        <DynamicsForm
          v-model="form_data"
          :render_data="model_form_field"
          :model="form_data"
          ref="dynamicsFormRef"
          label-position="top"
          require-asterisk-position="right"
          class="mb-24"
          label-width="auto"
        >
          <template #default>
            <el-form-item prop="name" :rules="base_form_data_rule.name">
              <template #label>
                <div class="flex align-center" style="display: inline-flex">
                  <div class="mr-4">
                    <span> {{ $t('views.model.modelForm.modeName.label') }} </span>
                  </div>
                  <el-tooltip effect="dark" placement="right">
                    <template #content>
                      <p>{{ $t('views.model.modelForm.modeName.tooltip') }}</p>
                    </template>
                    <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
                  </el-tooltip>
                </div>
              </template>
              <el-input
                v-model="base_form_data.name"
                maxlength="64"
                show-word-limit
                :placeholder="$t('views.model.modelForm.modeName.placeholder')"
              />
            </el-form-item>
            <el-form-item prop="model_type" :rules="base_form_data_rule.model_type">
              <template #label>
                <div class="flex align-center" style="display: inline-flex">
                  <span class="mr-4">{{ $t('views.model.modelForm.model_type.label') }} </span>
                  <el-tooltip effect="dark" placement="right">
                    <template #content>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip1') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip2') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip3') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip4') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip5') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip6') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip7') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip8') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip9') }}</p>
                      <p>{{ $t('views.model.modelForm.model_type.tooltip10') }}</p>
                    </template>
                    <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
                  </el-tooltip>
                </div>
              </template>
              <el-select
                v-loading="model_type_loading"
                @change="list_base_model($event, true)"
                v-model="base_form_data.model_type"
                class="w-full m-2"
                :placeholder="$t('views.model.modelForm.model_type.placeholder')"
              >
                <el-option
                  v-for="item in model_type_list"
                  :key="item.value"
                  :label="item.key"
                  :value="item.value"
                ></el-option>
              </el-select>
            </el-form-item>

            <el-form-item prop="model_name" :rules="base_form_data_rule.model_name">
              <template #label>
                <div class="flex align-center" style="display: inline-flex">
                  <div class="mr-4">
                    <span>{{ $t('views.model.modelForm.base_model.label') }} </span>
                    <!-- 供应商有模型广场页面时，紧跟基础模型标题展示跳转链接 -->
                    <ProviderSiteLink :siteMap="provider_site_map" site="model_plaza" />
                    <span class="color-danger ml-4">{{
                      $t('views.model.modelForm.base_model.tooltip')
                    }}</span>
                  </div>
                </div>
              </template>
              <el-select
                @change="getModelForm($event)"
                v-loading="base_model_loading"
                v-model="base_form_data.model_name"
                class="w-full m-2"
                :placeholder="$t('views.model.modelForm.base_model.placeholder')"
                filterable
                allow-create
                default-first-option
              >
                <el-option v-for="item in base_model_list" :key="item.name" :value="item.name">
                  <template #default>
                    <div class="flex align-center" style="display: inline-flex">
                      <div class="flex-between mr-4">
                        <span>{{ item.name }} </span>
                      </div>
                      <el-tooltip effect="dark" placement="right" v-if="item.desc">
                        <template #content>
                          <p class="w-280">{{ item.desc }}</p>
                        </template>
                        <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
                      </el-tooltip>
                    </div>
                  </template>
                </el-option>
              </el-select>
            </el-form-item>
            <el-form-item v-if="supports_feature_visible">
              <template #label>
                <span>{{ $t('views.model.modelForm.supports.title') }}</span>
              </template>
              <el-checkbox v-model="base_form_data.supports_tool_call">
                {{ $t('views.model.modelForm.supports.tool_call') }}
              </el-checkbox>
              <el-checkbox v-model="base_form_data.supports_json_schema">
                {{ $t('views.model.modelForm.supports.json_schema') }}
              </el-checkbox>
              <el-checkbox v-model="base_form_data.supports_json_object">
                {{ $t('views.model.modelForm.supports.json_object') }}
              </el-checkbox>
            </el-form-item>
          </template>
          <template #afterLabel="{ formfield }">
            <!-- 供应商有 API 文档页面时，在 API URL 标题后展示跳转链接 -->
            <ProviderSiteLink
              v-if="formfield.field === apiUrlField"
              :siteMap="provider_site_map"
              site="api_document"
            />
            <!-- 供应商有 API Key 页面时，在 API Key 标题后展示跳转链接 -->
            <ProviderSiteLink
              v-if="formfield.field === apiKeyField"
              :siteMap="provider_site_map"
              site="api_key"
            />
          </template>
        </DynamicsForm>
      </el-tab-pane>
      <el-tab-pane :label="$t('views.model.modelForm.title.advancedInfo')" name="advanced-info">
        <el-empty
          v-if="!base_form_data.model_type || !base_form_data.model_name"
          :description="$t('views.model.tip.emptyMessage1')"
        />
        <el-empty
          v-else-if="base_form_data.model_type === 'RERANKER'"
          :description="$t('views.model.tip.emptyMessage2')"
        />
        <div class="flex-between mb-8" v-else>
          <h5>{{ $t('views.model.modelForm.title.modelParams') }}</h5>
          <el-button
            type="text"
            @click.stop="openAddDrawer()"
            :disabled="
              !['TTS', 'MULTI', 'LLM', 'IMAGE', 'TTI', 'TTV', 'ITV', 'STT', 'EMBEDDING'].includes(
                base_form_data.model_type,
              )
            "
          >
            <AppIcon iconName="app-add-outlined" class="mr-4" /> {{ $t('common.add') }}
          </el-button>
        </div>
        <el-table
          :data="base_form_data.model_params_form"
          v-if="
            base_form_data.model_params_form?.length > 0 && base_form_data.model_type !== 'RERANKER'
          "
          class="mb-16"
        >
          <el-table-column
            prop="label"
            :label="$t('dynamicsForm.paramForm.name.label')"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              <span v-if="row.label && row.label.input_type === 'TooltipLabel'">{{
                row.label.label
              }}</span>
              <span v-else>{{ row.label }}</span>
            </template>
          </el-table-column>
          <el-table-column
            prop="field"
            :label="$t('dynamicsForm.paramForm.field.label')"
            show-overflow-tooltip
            width="95px"
          />
          <el-table-column :label="$t('dynamicsForm.paramForm.input_type.label')" width="110px">
            <template #default="{ row }">
              <el-tag size="small" type="info" class="info-tag">{{
                input_type_list.find((item) => item.value === row.input_type)?.label
              }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column
            prop="default_value"
            :label="$t('dynamicsForm.default.label')"
            show-overflow-tooltip
          />
          <el-table-column :label="$t('common.required')">
            <template #default="{ row }">
              <div @click.stop>
                <el-switch disabled size="small" v-model="row.required" />
              </div>
            </template>
          </el-table-column>

          <el-table-column :label="$t('common.operation')" align="left" width="90">
            <template #default="{ row, $index }">
              <span class="mr-4">
                <el-tooltip effect="dark" :content="$t('common.modify')" placement="top">
                  <el-button type="primary" text @click.stop="openAddDrawer(row, $index)">
                    <AppIcon iconName="app-edit"></AppIcon>
                  </el-button>
                </el-tooltip>
              </span>
              <el-tooltip effect="dark" :content="$t('common.delete')" placement="top">
                <el-button type="primary" text @click="deleteParam($index)">
                  <AppIcon iconName="app-delete"></AppIcon>
                </el-button>
              </el-tooltip>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>
    <template #footer>
      <span class="dialog-footer">
        <el-button @click="close">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="submit" :loading="loading">
          {{ $t('common.save') }}
        </el-button>
      </span>
    </template>
  </el-dialog>
  <AddParamDrawer ref="AddParamRef" @refresh="refresh" />
</template>
<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import type { Provider, BaseModel } from '@/api/type/model'
import type { Dict, KeyValue } from '@/api/type/common'
import ProviderApi from '@/api/model/provider'
import type { FormField } from '@/components/dynamics-form/type'
import DynamicsForm from '@/components/dynamics-form/index.vue'
import ProviderSiteLink from '@/views/model/component/ProviderSiteLink.vue'
import { getApiKeyField, getApiUrlField } from '@/views/model/component/data'
import AddParamDrawer from '@/views/model/component/AddParamDrawer.vue'
import { input_type_list } from '@/components/dynamics-form/constructor/data'
import type { FormRules } from 'element-plus'
import { MsgError, MsgSuccess, MsgWarning } from '@/utils/message'
import { t } from '@/locales'
import { loadSharedApi } from '@/utils/dynamics-api/shared-api'
import useStore from '@/stores'

const route = useRoute()
const { user } = useStore()

const apiType = computed(() => {
  if (route.path.includes('shared')) {
    return 'systemShare'
  } else if (route.path.includes('resource-management')) {
    return 'systemManage'
  } else {
    return 'workspace'
  }
})
const providerValue = ref<Provider>()
const dynamicsFormRef = ref<InstanceType<typeof DynamicsForm>>()
const emit = defineEmits(['change', 'submit'])
const loading = ref<boolean>(false)
const model_type_loading = ref<boolean>(false)
const base_model_loading = ref<boolean>(false)
const model_type_list = ref<Array<KeyValue<string, string>>>([])

const base_model_list = ref<Array<BaseModel>>()
const model_form_field = ref<Array<FormField>>([])
const dialogVisible = ref<boolean>(false)
const activeName = ref('base-info')
const AddParamRef = ref()

// 供应商相关页面（官网 / 模型广场 / API 文档 / API Key）
const provider_site_map = computed(() => providerValue.value?.site_map || {})
// 凭证表单中 API URL 输入框对应的 field，用于在其标题后追加跳转链接
const apiUrlField = computed(() => getApiUrlField(model_form_field.value))
// 凭证表单中 API Key 输入框对应的 field，用于在其标题后追加跳转链接
const apiKeyField = computed(() => getApiKeyField(model_form_field.value))

const base_form_data_rule = ref<FormRules>({
  name: {
    required: true,
    trigger: 'blur',
    message: t('views.model.modelForm.modeName.requiredMessage'),
  },
  model_type: {
    required: true,
    trigger: 'change',
    message: t('views.model.modelForm.model_type.requiredMessage'),
  },
  model_name: {
    required: true,
    trigger: 'change',
    message: t('views.model.modelForm.base_model.requiredMessage'),
  },
})

const base_form_data = ref<{
  name: string
  model_type: string
  model_name: string
  model_params_form: any
  supports_tool_call: boolean
  supports_json_schema: boolean
  supports_json_object: boolean
}>({
  name: '',
  model_type: '',
  model_name: '',
  model_params_form: [],
  supports_tool_call: true,
  supports_json_schema: true,
  supports_json_object: true,
})

// 只有 LLM、IMAGE、MULTI 类型的大模型才需要维护“支持的功能”
const supports_feature_visible = computed(() =>
  ['LLM', 'IMAGE', 'MULTI'].includes(base_form_data.value.model_type),
)

const credential_form_data = ref<Dict<any>>({})

const form_data = computed({
  get: () => {
    return {
      ...credential_form_data.value,
      name: base_form_data.value.name,
      model_type: base_form_data.value.model_type,
      model_name: base_form_data.value.model_name,
      model_params_form: base_form_data.value.model_params_form,
    }
  },
  set: (event: any) => {
    credential_form_data.value = event
  },
})

// 基础模型确定后，聚焦 API URL 输入框；若 API URL 已有默认值，则改为聚焦 API Key 输入框
const focusCredentialInput = (fields: Array<FormField>) => {
  const isUrlField = (f: FormField) =>
    f.input_type === 'TextInput' && /(url|base|endpoint)/i.test(f.field || '')
  const isKeyField = (f: FormField) =>
    f.input_type === 'PasswordInput' && /(api_key|access_key|(^|_)ak$)/i.test(f.field || '')
  const urlField = fields.find(isUrlField)
  const keyField = fields.find(isKeyField)
  const target = urlField && urlField.default_value ? keyField : urlField
  if (!target) {
    return
  }
  // 等待动态表单渲染完成(字段列表更新 + 子组件挂载)后再聚焦
  nextTick(() => {
    setTimeout(() => dynamicsFormRef.value?.focusField(target.field), 0)
  })
}

const getModelForm = (model_name: string) => {
  if (!form_data.value.model_type) {
    MsgWarning(t('views.model.modelForm.model_type.requiredMessage'))
    base_form_data.value.model_name = ''
    return
  }
  if (providerValue.value) {
    ProviderApi.getModelCreateForm(
      providerValue.value.provider,
      form_data.value.model_type,
      model_name,
    ).then((ok) => {
      model_form_field.value = ok.data
      // 渲染动态表单
      dynamicsFormRef.value?.render(model_form_field.value, undefined)
      // 基础模型确定后，自动聚焦凭证输入框
      focusCredentialInput(model_form_field.value)
    })

    ProviderApi.listBaseModelParamsForm(
      providerValue.value.provider,
      form_data.value.model_type,
      model_name,
      base_model_loading,
    ).then((ok) => {
      base_form_data.value.model_params_form = ok.data
    })
  }
}

const open = (provider: Provider, model_type?: string) => {
  ProviderApi.listModelType(provider.provider, model_type_loading).then((ok) => {
    model_type_list.value = ok.data
  })
  providerValue.value = provider
  dialogVisible.value = true
  base_form_data.value.model_type = model_type || ''
  activeName.value = 'base-info'
  if (model_type) {
    list_base_model(model_type)
  }
}

const list_base_model = (model_type: any, change?: boolean) => {
  if (change) {
    base_form_data.value.model_name = ''
    base_form_data.value.model_params_form = []
    base_form_data.value.supports_tool_call = true
    base_form_data.value.supports_json_schema = true
    base_form_data.value.supports_json_object = true
  }
  if (providerValue.value) {
    ProviderApi.listBaseModel(providerValue.value.provider, model_type, base_model_loading).then(
      (ok) => {
        base_model_list.value = ok.data
      },
    )
  }
}

const close = () => {
  base_form_data.value = {
    name: '',
    model_type: '',
    model_name: '',
    model_params_form: [],
    supports_tool_call: true,
    supports_json_schema: true,
    supports_json_object: true,
  }
  credential_form_data.value = {}
  model_form_field.value = []
  base_model_list.value = []
  loading.value = false
  dialogVisible.value = false
}
const submit = () => {
  dynamicsFormRef.value
    ?.validate()
    .then(() => {
      if (providerValue.value) {
        loadSharedApi({ type: 'model', systemType: apiType.value })
          .createModel(
            {
              ...base_form_data.value,
              // 仅 LLM/IMAGE/MULTI 维护工具调用/结构化输出能力，其他类型不下发该配置
              config: supports_feature_visible.value
                ? {
                    supports: {
                      tool_call: base_form_data.value.supports_tool_call,
                      json_schema: base_form_data.value.supports_json_schema,
                      json_object: base_form_data.value.supports_json_object,
                    },
                  }
                : {},
              credential: credential_form_data.value,
              provider: providerValue.value.provider,
            },
            loading,
          )
          .then((ok: any) => {
            close()
            MsgSuccess(t('views.model.tip.createSuccessMessage'))
            emit('submit')
            return user.profile()
          })
      }
    })
    .catch(() => {
      MsgError(t('views.model.tip.createErrorMessage'))
    })
}

function openAddDrawer(data?: any, index?: any) {
  AddParamRef.value?.open(data, index)
}

function deleteParam(index: any) {
  base_form_data.value.model_params_form.splice(index, 1)
}

function refresh(data: any, index: any) {
  for (let i = 0; i < base_form_data.value.model_params_form.length; i++) {
    const field = base_form_data.value.model_params_form[i].field
    let label = base_form_data.value.model_params_form[i].label
    if (label && label.input_type === 'TooltipLabel') {
      label = label.label
    }
    let label2 = data.label
    if (label2 && label2.input_type === 'TooltipLabel') {
      label2 = label2.label
    }

    if (field === data.field && index !== i) {
      MsgError(t('views.model.tip.errorMessage') + data.field)
      return
    }
    if (label === label2 && index !== i) {
      MsgError(t('views.model.tip.errorMessage') + label)
      return
    }
  }
  if (![undefined, null].includes(index)) {
    base_form_data.value.model_params_form.splice(index, 1, data)
  } else {
    base_form_data.value.model_params_form.push(data)
  }
}

const toSelectProvider = () => {
  close()
  emit('change')
}
defineExpose({ open, close })
</script>
<style lang="scss" scoped>
.select-provider {
  font-size: 16px;
  color: rgba(100, 106, 115, 1);
  font-weight: 400;
  line-height: 24px;
  cursor: pointer;

  &:hover {
    color: var(--el-color-primary);
  }
}

.active-breadcrumb {
  font-size: 16px;
  color: var(--el-text-color-primary);
  font-weight: 500;
  line-height: 24px;
}
</style>
