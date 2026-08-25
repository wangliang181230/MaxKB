<template>
  <el-drawer
    v-model="debugVisible"
    size="60%"
    :append-to-body="true"
    :modal="false"
    :show-close="false"
    class="tool-debug-drawer"
  >
    <template #header>
      <div class="flex align-center" style="margin-left: -8px; position: relative; width: 100%">
        <el-button class="cursor mr-4" link @click.prevent="debugVisible = false">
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
            :preview-builder="buildPreviewPairs"
            :detail-builder="buildDetailSections"
            @apply="applyHistoryPayload"
          />
        </div>
      </div>
    </template>
    <div>
      <div v-if="form.init_field_list.length > 0" class="mb-16">
        <h4 class="title-decoration-1 mb-16">
          {{ $t('common.param.initParam') }}
        </h4>
        <el-card shadow="never" class="card-never" style="--el-card-padding: 12px">
          <DynamicsForm
            v-model="form.init_params"
            :model="form.init_params"
            label-position="top"
            require-asterisk-position="right"
            :render_data="form.init_field_list"
            ref="dynamicsFormRef"
          >
          </DynamicsForm>
        </el-card>
      </div>
      <div v-if="form.debug_field_list.length > 0" class="mb-16">
        <h4 class="title-decoration-1 mb-16">
          {{ $t('common.param.inputParam') }}
        </h4>
        <el-card shadow="never" class="card-never" style="--el-card-padding: 12px">
          <el-form
            ref="FormRef"
            :model="form"
            label-position="top"
            require-asterisk-position="right"
            hide-required-asterisk
            v-loading="loading"
            @submit.prevent
          >
            <template v-for="(item, index) in form.debug_field_list" :key="index">
              <el-form-item
                :label="item.name"
                :prop="'debug_field_list.' + index + '.value'"
                :rules="{
                  required: item.is_required,
                  message: $t('views.tool.form.param.inputPlaceholder'),
                  trigger: 'blur',
                }"
              >
                <template #label>
                  <div class="flex">
                    <span
                      >{{ item.name }}
                      <el-tooltip
                        v-if="item.desc"
                        effect="dark"
                        placement="right"
                        popper-class="max-w-200"
                      >
                        <template #content>
                          {{ item.desc }}
                        </template>
                        <AppIcon iconName="app-warning" class="app-warning-icon"></AppIcon>
                      </el-tooltip>
                      <span class="color-danger" v-if="item.is_required">*</span></span
                    >
                    <el-tag size="small" type="info" class="info-tag ml-4">{{ item.type }}</el-tag>
                  </div>
                </template>
                <el-input
                  v-model="item.value"
                  :placeholder="$t('views.tool.form.param.inputPlaceholder')"
                />
              </el-form-item>
            </template>
          </el-form>
        </el-card>
      </div>

      <el-button type="primary" @click="submit(FormRef)" :loading="loading">
        {{ $t('views.tool.form.debug.run') }}
      </el-button>
      <div v-if="showResult" class="mt-8">
        <h4 class="title-decoration-1 mb-16 mt-16">
          {{ $t('views.tool.form.debug.runResult') }}
        </h4>
        <div class="mb-16">
          <el-alert
            v-if="isSuccess"
            :title="$t('views.tool.form.debug.runSuccess')"
            type="success"
            show-icon
            :closable="false"
          />
          <el-alert
            v-else
            :title="$t('views.tool.form.debug.runFailed')"
            type="error"
            show-icon
            :closable="false"
          />
        </div>

        <p class="lighter mb-8">{{ $t('views.tool.form.debug.output') }}</p>

        <el-card :class="isSuccess ? '' : 'color-danger'" class="pre-wrap" shadow="never">
          {{ String(result) == '0' ? 0 : result || '-' }}
        </el-card>
      </div>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { ref, reactive, watch, computed, nextTick } from 'vue'
import type { FormInstance } from 'element-plus'
import { useRoute } from 'vue-router'
import DynamicsForm from '@/components/dynamics-form/index.vue'
import DebugHistorySelect from '@/components/debug-history-select/index.vue'
import { loadSharedApi } from '@/utils/dynamics-api/shared-api'
import { hashCode, maskSecret, isDebugValueEmpty } from '@/utils/tool-debug-history'
import { t } from '@/locales'

const route = useRoute()

const apiType = computed(() => {
  if (route.path.includes('shared')) {
    return 'systemShare'
  } else if (route.path.includes('resource-management')) {
    return 'systemManage'
  } else {
    return 'workspace'
  }
})
const FormRef = ref()
const dynamicsFormRef = ref()
const loading = ref(false)
const debugVisible = ref(false)
const showResult = ref(false)
const isSuccess = ref(false)
const result = ref('')

const form = ref<any>({
  debug_field_list: [],
  code: '',
  input_field_list: [],
  init_field_list: [],
  init_params: {},
})

// 调试参数历史：缓存与选择 UI 由 DebugHistorySelect 组件统一管理，密码等敏感参数写入缓存仅在展示时脱敏
const historySelectRef = ref()
const passwordFields = ref<string[]>([])

const buildPreviewPairs = (payload: any) => payload?.debug_field_list || []

const buildDetailSections = (payload: any) => [
  {
    title: t('common.param.initParam'),
    pairs: Object.entries(payload?.init_params || {})
      .filter(([, value]) => value !== '' && value !== undefined && value !== null)
      .map(([name, value]) => ({
        name,
        value: passwordFields.value.includes(name) ? maskSecret(value) : value,
      })),
  },
  { title: t('common.param.inputParam'), pairs: payload?.debug_field_list || [] },
]

// 获取焦点：优先定位到第一个未填的必填项，其次第一个未填项
const focusFirstEmptyInput = () => {
  nextTick(() => {
    setTimeout(() => {
      const containers: Array<{ el: HTMLElement; requiredOnly: boolean }> = []
      if (dynamicsFormRef.value?.$el) {
        containers.push({ el: dynamicsFormRef.value.$el as HTMLElement, requiredOnly: true })
      }
      if (FormRef.value?.$el) {
        containers.push({ el: FormRef.value.$el as HTMLElement, requiredOnly: true })
      }
      if (dynamicsFormRef.value?.$el) {
        containers.push({ el: dynamicsFormRef.value.$el as HTMLElement, requiredOnly: false })
      }
      if (FormRef.value?.$el) {
        containers.push({ el: FormRef.value.$el as HTMLElement, requiredOnly: false })
      }
      for (const { el, requiredOnly } of containers) {
        const inputs = el.querySelectorAll<HTMLInputElement>(`${requiredOnly ? '.is-required' : '.el-form-item'} input`)
        for (const input of inputs) {
          if (input && !input.value) {
            input.focus()
            return
          }
        }
      }
    }, 300)
  })
}

// 阻止调试界面的密码输入框触发浏览器“保存密码”弹窗：
// 1. native form 设为 autocomplete=off 并拦截提交，避免回车隐式提交被密码管理器识别为登录
// 2. 密码框默认 readonly（聚焦后才释放），密码管理器基本不会识别 readonly 密码框
const hardenPasswordInputs = () => {
  const root = document.querySelector('.tool-debug-drawer')
  if (!root) return
  root.querySelectorAll('form').forEach((form) => {
    if ((form as HTMLElement).dataset.pwdGuard === '1') return
    ;(form as HTMLElement).dataset.pwdGuard = '1'
    form.setAttribute('autocomplete', 'off')
    form.addEventListener(
      'submit',
      (e) => {
        e.preventDefault()
      },
      { capture: true },
    )
  })
  root.querySelectorAll<HTMLInputElement>('input[type="password"]').forEach((input) => {
    if (input.dataset.pwdGuard === '1') return
    input.dataset.pwdGuard = '1'
    // 已被聚焦（如焦点定位逻辑先聚焦了空密码框）的输入框不加 readonly，否则会卡住用户输入
    if (document.activeElement === input) return
    input.setAttribute('readonly', 'readonly')
    const unlock = () => input.removeAttribute('readonly')
    // pointerdown 早于 focus/click，覆盖鼠标点击；focus 覆盖 Tab/程序化聚焦
    input.addEventListener('pointerdown', unlock, { once: true })
    input.addEventListener('focus', unlock, { once: true })
  })
}

const applyHistoryPayload = (payload: any) => {
  if (!payload) return
  form.value.debug_field_list.forEach((field: any) => {
    const recorded = (payload.debug_field_list || []).find((f: any) => f.name === field.name)
    // 空值参数不会被记录，回填时同样以记录为准：记录中没有的输入参数同步清空
    field.value = recorded ? recorded.value : ''
  })
  // 以当前表单的启动参数字段为准：记录中没有的字段同步清空，而不是保留旧值
  const recordedInitParams = payload.init_params || {}
  const appliedInitParams: any = {}
  Object.keys(form.value.init_params || {}).forEach((field) => {
    appliedInitParams[field] = recordedInitParams[field] !== undefined ? recordedInitParams[field] : undefined
  })
  form.value.init_params = appliedInitParams
  // 回填后同步执行获取焦点逻辑
  focusFirstEmptyInput()
}

watch(debugVisible, (bool) => {
  if (!bool) {
    showResult.value = false
    isSuccess.value = false
    result.value = ''
    historySelectRef.value?.reset()
    form.value = {
      debug_field_list: [],
      code: '',
      input_field_list: [],
      init_field_list: [],
      init_params: {},
    }
  }
})

const submit = async (formEl: FormInstance | undefined) => {
  const validate = formEl ? formEl.validate() : Promise.resolve()
  Promise.all([dynamicsFormRef.value?.validate(), validate]).then(() => {
    // 参数值为空的不记录到历史记录中
    const historyDebugFields = form.value.debug_field_list
      .filter(({ value }: any) => !isDebugValueEmpty(value))
      .map(({ name, value }: any) => ({ name, value }))
    const historyInitParams = Object.fromEntries(
      Object.entries({ ...form.value.init_params }).filter(([, value]) => !isDebugValueEmpty(value)),
    )
    if (historyDebugFields.length > 0 || Object.keys(historyInitParams).length > 0) {
      historySelectRef.value?.save({
        debug_field_list: historyDebugFields,
        init_params: historyInitParams,
      })
    }
    loadSharedApi({ type: 'tool', systemType: apiType.value })
      .postToolDebug(form.value, loading)
      .then((res: any) => {
        if (res.code === 500) {
          showResult.value = true
          isSuccess.value = false
          result.value = res.message
        } else {
          showResult.value = true
          isSuccess.value = true
          result.value = res.data
        }
      })
  })
}

const open = (data: any) => {
  if (data.input_field_list.length > 0) {
    data.input_field_list.forEach((item: any) => {
      form.value.debug_field_list.push({
        value: (item.default_value || ''),
        ...item,
      })
    })
  }
  form.value.code = data.code
  form.value.input_field_list = data.input_field_list
  form.value.init_field_list = (data.init_field_list || []).map((item: any) => {
    if (item.input_type === 'PasswordInput') {
      return {
        ...item,
        default_value: undefined, // 清除密码框的默认值
        attrs: { ...(item.attrs || {}), autocomplete: 'new-password' }, // 添加 autocomplete 属性到 PasswordInput，屏蔽浏览器的密码自动填充功能
      }
    }
    return item
  })
  const password_fields = (data.init_field_list || [])
    .filter((item: any) => item.input_type === 'PasswordInput')
    .map((item: any) => item.field)
  passwordFields.value = password_fields
  const init_params = (data.init_field_list || [])
    .map((item: any) => {
      if (password_fields.includes(item.field)) {
        return { [item.field]: undefined }
      }
      if (item.show_default_value === false) {
        return { [item.field]: undefined }
      }
      return { [item.field]: item.default_value }
    })
    .reduce((x: any, y: any) => ({ ...x, ...y }), {})
  const data_init_params = { ...(data.init_params || {}) }
  password_fields.forEach((field: string) => {
    delete data_init_params[field]
  })
  form.value.init_params = { ...init_params, ...data_init_params }
  const historySuffix = String(data?.id || hashCode(data.code || ''))
  debugVisible.value = true
  focusFirstEmptyInput()
  nextTick(() => {
    // 组件挂载后加载历史并默认回填最近一条
    historySelectRef.value?.init(historySuffix)
    setTimeout(() => {
      hardenPasswordInputs()
    }, 300)
  })
}

defineExpose({
  open,
})
</script>
<style lang="scss"></style>
