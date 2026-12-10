<template>
  <el-card shadow="never" class="layout-bg mt-8" style="--el-card-padding: 8px 12px">
    <el-tooltip
      effect="dark"
      placement="top"
      :disabled="!toolCallsContent.tool_call_id"
      :content="`tool_call_id: ${toolCallsContent.tool_call_id}`"
    >
      <div class="flex-between cursor" @click="showContent = !showContent">
        <div class="flex align-center" style="line-height: 20px">
          <el-avatar
            v-if="toolCallsContent.icon"
            shape="square"
            :size="24"
            style="background: none"
            class="mr-4"
          >
            <img :src="toolCallsContent.icon" alt="" />
          </el-avatar>
          <ToolIcon v-else :size="24" class="mr-4" />
          <span class="ml-4">{{ toolCallsContent.title || '-' }}</span>
          <!-- 每批工具的第一个工具标题右边展示生成调用参数消耗的输入/输出 token -->
          <span
            v-if="toolCallsContent.args_tokens"
            class="ml-8 color-secondary"
            style="font-size: 12px"
          >
            {{ $t('aiChat.KnowledgeSource.consume') }}: ( in: {{ toolCallsContent.args_tokens.in }}, out:
            {{ toolCallsContent.args_tokens.out }} )
          </span>
        </div>
        <div>
          <el-icon class="arrow-icon" :class="showContent ? 'rotate-180' : ''">
            <ArrowDown />
          </el-icon>
        </div>
      </div>
    </el-tooltip>
    <el-collapse-transition>
      <div v-show="showContent">
        <Content :content="toolCallsContent"></Content>
      </div>
    </el-collapse-transition>
  </el-card>
</template>
<script lang="ts" setup>
import Content from './content/index.vue'
import { ref, computed } from 'vue'
import { type ToolCalls } from './index'
import defaultIcon from '@/assets/workflow/icon_robot.svg'
const props = defineProps<{ content?: string }>()

const toolCallsContent = computed<ToolCalls>(() => {
  try {
    return JSON.parse(props.content ? props.content : '{}')
  } catch (error) {
    return { type: 'simple-tool-calls', icon: '', title: '', content: {} }
  }
})

const showContent = ref<boolean>(false)
</script>
<style lang="scss" scoped></style>
