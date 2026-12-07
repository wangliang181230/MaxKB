<template>
  <div class="flex align-center">
    <el-select
      v-model="selectedIndex"
      class="debug-history-select"
      style="width: 300px"
      :placeholder="$t('views.tool.form.debug.paramHistory')"
      @change="handleSelect"
    >
      <el-option
        v-for="(item, index) in historyList"
        :key="index"
        :label="formatLabel(item)"
        :value="index"
      >
        <el-tooltip
          effect="dark"
          placement="left"
          :show-after="200"
          popper-class="debug-history-tooltip"
        >
          <template #content>
            <div style="white-space: pre-line; max-width: 480px">{{ formatDetail(item) }}</div>
          </template>
          <div class="w-full flex align-center">
            <span class="ellipsis-1" style="flex: 1">{{ formatLabel(item) }}</span>
            <el-button class="debug-history-delete ml-8" link @click.stop="removeItem(index)">
              <el-icon :size="14">
                <Close />
              </el-icon>
            </el-button>
          </div>
        </el-tooltip>
      </el-option>
    </el-select>
    <el-button v-if="historyList.length > 0" text @click="clearAll" class="ml-8">
      {{ $t('views.tool.form.debug.clearHistory') }}
    </el-button>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import {
  readDebugHistory,
  pushDebugHistory,
  removeDebugHistory,
  clearDebugHistory,
  formatHistoryPreview,
  formatHistoryDetail,
  type DebugHistoryItem,
} from '@/utils/tool-debug-history'

// 调试参数历史选择器：统一管理 localStorage 缓存（最近 10 次）、下拉选择、hover 明细、单条删除与清空，
// 具体参数结构由使用方通过 previewBuilder / detailBuilder 转换，回填时以 apply 事件透传 payload
const HISTORY_STORAGE_PREFIX = 'maxkb_tool_debug_history_v2_'

const props = defineProps<{
  // payload -> 下拉项短预览的参数列表
  previewBuilder: (payload: any) => Array<{ name: string; value: any }>
  // payload -> hover 明细的参数分组（逐行展示）
  detailBuilder: (payload: any) => Array<{ title?: string; pairs: Array<{ name: string; value: any }> }>
}>()

const emit = defineEmits<{ (e: 'apply', payload: any): void }>()

const storageKey = ref('')
const historyList = ref<DebugHistoryItem[]>([])
const selectedIndex = ref<number>()

const formatLabel = (item: DebugHistoryItem) =>
  formatHistoryPreview(item.time, props.previewBuilder(item.payload))

const formatDetail = (item: DebugHistoryItem) =>
  formatHistoryDetail(item.time, props.detailBuilder(item.payload))

/**
 * 加载指定工具的历史，并默认回填最近一条
 */
const init = (idOrCode: string) => {
  storageKey.value = `${HISTORY_STORAGE_PREFIX}${idOrCode || ''}`
  historyList.value = readDebugHistory(storageKey.value)
  selectedIndex.value = undefined
  if (historyList.value.length > 0) {
    emit('apply', historyList.value[0].payload)
  }
}

/**
 * 记录一次调试参数（与最近一条相同自动去重，超出 10 条自动裁剪）
 */
const save = (payload: any) => {
  let cloned: any
  try {
    cloned = JSON.parse(JSON.stringify(payload ?? null))
  } catch (e) {
    return
  }
  historyList.value = pushDebugHistory(storageKey.value, historyList.value, {
    time: Date.now(),
    payload: cloned,
  })
}

const handleSelect = (index?: number) => {
  if (typeof index !== 'number' || !historyList.value[index]) return
  emit('apply', historyList.value[index].payload)
  selectedIndex.value = undefined
}

const removeItem = (index: number) => {
  historyList.value = removeDebugHistory(storageKey.value, historyList.value, index)
  selectedIndex.value = undefined
}

const clearAll = () => {
  clearDebugHistory(storageKey.value)
  historyList.value = []
  selectedIndex.value = undefined
}

const reset = () => {
  historyList.value = []
  selectedIndex.value = undefined
}

defineExpose({ init, save, reset })
</script>

<style lang="scss" scoped></style>
