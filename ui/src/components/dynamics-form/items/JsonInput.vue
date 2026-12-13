<template>
  <div style="width: 100%" class="function-CodemirrorEditor">
    <Codemirror
      v-bind="$attrs"
      ref="cmRef"
      v-model="model_value"
      :extensions="extensions"
      :style="codemirrorStyle"
      :tab-size="4"
      :autofocus="true"
    />
    <div class="function-CodemirrorEditor__format">
      <el-button text class="json-input__action" @click="format">
        <el-icon size="16"><DocumentChecked /></el-icon>
      </el-button>
    </div>
    <div class="function-CodemirrorEditor__footer">
      <el-button text class="json-input__action" @click="openCodemirrorDialog">
        <AppIcon iconName="app-magnify" style="font-size: 16px"></AppIcon>
      </el-button>
    </div>
    <!-- Codemirror 弹出层 -->
    <el-dialog
      v-model="dialogVisible"
      :title="title || $t('dynamicsForm.default.label')"
      append-to-body
      fullscreen
    >
      <div class="function-CodemirrorEditor__dialog">
        <Codemirror
          v-model="cloneContent"
          :extensions="extensions"
          :style="codemirrorStyle"
          :tab-size="4"
          :autofocus="true"
          style="
            height: calc(100vh - 160px) !important;
            border: 1px solid #bbbfc4;
            border-radius: 4px;
          "
        />
        <div class="function-CodemirrorEditor__format">
          <el-button text class="json-input__action" @click="format_dialog">
            <el-icon size="16"><DocumentChecked /></el-icon>
          </el-button>
        </div>
      </div>
      <template #footer>
        <div class="dialog-footer mt-24">
          <el-button type="primary" @click="submitDialog"> {{ $t('common.confirm') }}</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>
<script setup lang="ts">
import { json, jsonParseLinter } from '@codemirror/lang-json'
import { oneDark } from '@codemirror/theme-one-dark'
import { Codemirror } from 'vue-codemirror'
import { linter } from '@codemirror/lint'
import { computed, ref, watch } from 'vue'
import { t } from '@/locales'
const props = withDefaults(
  defineProps<{ modelValue?: any; title?: string; textMode?: boolean }>(),
  {
    modelValue: () => ({}),
    title: '',
    textMode: false,
  },
)
const emit = defineEmits(['update:modelValue'])

const cache_model_value_str = ref<string>()

// 外部整体替换 modelValue（如历史参数回填）时丢弃内部缓存，否则 getter 永远返回缓存的旧字符串；
// 自身输入触发的 emit 与缓存内容一致，不会被误清
watch(
  () => props.modelValue,
  (val) => {
    if (cache_model_value_str.value === undefined) return
    try {
      // 文本模式下 modelValue 就是 JSON 原文，先解析再比内容
      const current = typeof val === 'string' ? JSON.parse(val) : val
      if (JSON.stringify(current) !== JSON.stringify(JSON.parse(cache_model_value_str.value))) {
        cache_model_value_str.value = undefined
      }
    } catch (e) {
      cache_model_value_str.value = undefined
    }
  },
)

const model_value = computed({
  get: () => {
    if (cache_model_value_str.value) {
      return cache_model_value_str.value
    }
    // 外部传入原始 JSON 文本（如默认模板，含重复占位键）时直接展示，不做对象化转换
    if (typeof props.modelValue === 'string') {
      return props.modelValue
    }
    return JSON.stringify(props.modelValue, null, 4)
  },
  set: (v: string) => {
    if (!v) {
      emit('update:modelValue', props.textMode ? '' : JSON.parse('{}'))
    } else {
      try {
        cache_model_value_str.value = v
        emit('update:modelValue', props.textMode ? v : JSON.parse(v))
      } catch (e) {}
    }
  },
})

const extensions = [json(), linter(jsonParseLinter()), oneDark]

const codemirrorStyle = {
  height: '210px!important',
  width: '100%',
}

// 弹出框相关代码
const dialogVisible = ref<boolean>(false)

const cloneContent = ref<string>('')

const openCodemirrorDialog = () => {
  cloneContent.value = model_value.value
  dialogVisible.value = true
}

const format = () => {
  try {
    const json_str = JSON.parse(model_value.value)
    model_value.value = JSON.stringify(json_str, null, 4)
  } catch (e) {}
}

// 全屏弹窗内没有 model_value 缓存通道，直接对编辑中的文本格式化
const format_dialog = () => {
  try {
    cloneContent.value = JSON.stringify(JSON.parse(cloneContent.value), null, 4)
  } catch (e) {}
}

function submitDialog() {
  model_value.value = cloneContent.value
  dialogVisible.value = false
}
/**
 * 校验格式
 * @param rule
 * @param value
 * @param callback
 */
const validate_rules = (rule: any, value: any, callback: any) => {
  if (model_value.value) {
    try {
      JSON.parse(model_value.value)
    } catch (e) {
      callback(new Error(t('dynamicsForm.tip.jsonMessage')))
      return false
    }
  }
  return true
}

defineExpose({ validate_rules: validate_rules })
</script>
<style lang="scss">
.function-CodemirrorEditor__footer {
  position: absolute;
  bottom: 10px;
  right: 10px;
}
.function-CodemirrorEditor {
  position: relative;
}
.function-CodemirrorEditor__format {
  position: absolute;
  top: 10px;
  right: 10px;
}
.function-CodemirrorEditor__dialog {
  position: relative;
}
// oneDark 深色底上默认滚动条又粗又突兀，统一改细、圆角、半透白（弹窗 append-to-body
// 挂在 body 下，故 __dialog 也单独命中）
.function-CodemirrorEditor .cm-scroller,
.function-CodemirrorEditor__dialog .cm-scroller {
  scrollbar-width: thin;
  scrollbar-color: rgba(255, 255, 255, 0.22) transparent;

  &::-webkit-scrollbar {
    width: 8px;
    height: 8px;
  }

  &::-webkit-scrollbar-track,
  &::-webkit-scrollbar-corner {
    background: transparent;
  }

  &::-webkit-scrollbar-thumb {
    background: rgba(255, 255, 255, 0.22);
    border-radius: 4px;

    &:hover {
      background: rgba(255, 255, 255, 0.38);
    }
  }
}
// 按钮悬浮在 oneDark 深色编辑器背景上，el-button 默认的 info 灰色对比度不够，
// 改用浅色并在 hover 时加半透亮底块突出可点击区域（含全屏弹窗内的格式化按钮）
.function-CodemirrorEditor .json-input__action.el-button,
.function-CodemirrorEditor__dialog .json-input__action.el-button {
  color: #dadee6;
  background-color: rgba(255, 255, 255, 0.08);
  border-radius: 4px;

  &:hover,
  &:focus {
    color: #ffffff;
    background-color: rgba(255, 255, 255, 0.2);
  }

  &:active {
    background-color: rgba(255, 255, 255, 0.28);
  }
}
</style>
