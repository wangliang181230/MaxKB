<template>
  <span class="provider-site-link" v-if="url">
    <el-link :href="url" target="_blank" rel="noopener noreferrer" type="primary" underline="never">
      <el-icon class="mr-4"><TopRight /></el-icon>
      <span>{{ label }}</span>
    </el-link>
  </span>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { siteLabelKeyMap } from '@/views/model/component/data'

const props = defineProps<{
  // 供应商页面映射：{页面标识: 地址}
  siteMap?: Record<string, string>
  // 需要展示的页面标识：official_website / model_plaza / api_document / api_key
  site: 'official_website' | 'model_plaza' | 'api_document' | 'api_key'
}>()

const { t } = useI18n()

const url = computed(() => props.siteMap?.[props.site] || '')
const label = computed(() => (url.value ? t(siteLabelKeyMap[props.site]) : ''))
</script>
<style lang="scss" scoped>
// 紧挨在表单标题后面，字号略小于标题并取消其加粗
.provider-site-link {
  margin-left: 10px;
  margin-right: 10px;
  font-size: 12px;
  font-weight: 400;
  padding-bottom: 4px;
  vertical-align: middle;
  display: inline-block;
}
</style>
