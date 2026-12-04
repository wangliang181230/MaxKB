<template>
  <div class="p-16-24">
    <h2 class="mb-16">{{ $t('views.longTermMemory.title') }}</h2>

    <el-card style="--el-card-padding: 24px">
      <div class="mb-16 flex-between">
        <div class="flex align-center">
          <div class="flex-between complex-search">
            <el-select
              v-model="search_type"
              class="complex-search__left"
              @change="search_type_change"
              style="width: 120px"
            >
              <el-option :label="$t('views.longTermMemory.chatUser')" value="username" />
            </el-select>
            <el-input
              v-model="search_form[search_type]"
              @change="handleSearch"
              :placeholder="$t('common.search')"
              class="w-360"
              clearable
            />
          </div>
          <el-date-picker
            v-model="extractTimeRange"
            type="daterange"
            unlink-panels
            value-format="YYYY-MM-DD"
            range-separator="-"
            :start-placeholder="$t('views.longTermMemory.startTime')"
            :end-placeholder="$t('views.longTermMemory.endTime')"
            class="ml-12"
            style="width: 260px"
            @change="handleSearch"
          />
          <el-tooltip effect="dark" :content="$t('common.refresh')" placement="top">
            <el-button class="ml-12" @click="getList" :loading="loading">
              <AppIcon iconName="app-refresh"></AppIcon>
            </el-button>
          </el-tooltip>
        </div>
        <div class="flex align-center">
          <el-button type="primary" @click="openCreateDialog" v-if="canEdit">
            <el-icon>
              <Plus />
            </el-icon>
            {{ $t('views.longTermMemory.addTitle') }}
          </el-button>
        </div>
      </div>

      <app-table
        :data="tableData"
        :pagination-config="paginationConfig"
        @sizeChange="handleSizeChange"
        @changePage="getList"
        @row-click="handleRowClick"
        :class="{ 'row-clickable': canEdit }"
        v-loading="loading"
        storeKey="longTermMemory"
      >
        <el-table-column prop="chat_user_id" :label="$t('views.longTermMemory.chatUser')" width="140">
          <template #default="{ row }">
            <el-link
              v-if="row.asker?.username"
              type="primary"
              underline="always"
              :title="$t('views.longTermMemory.viewChatLog')"
              @click.stop="goToChatLog(row)"
            >
              {{ row.asker.username }}
            </el-link>
            <span v-else :title="row.chat_user_id">{{ row.chat_user_id }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('views.longTermMemory.memory')">
          <template #default="{ row }">
            <span class="table-memory" :title="row.memory">{{ row.memory || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('views.longTermMemory.lastExtractTime')" align="center" width="170">
          <template #default="{ row }">
            {{ row.last_extract_time ? datetimeFormat(row.last_extract_time) : '-' }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('views.longTermMemory.updateTime')" align="center" width="170">
          <template #default="{ row }">
            {{ datetimeFormat(row.update_time) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('common.operation')" align="center" width="100">
          <template #default="{ row }">
            <el-button type="primary" link @click.stop="openEditDialog(row)" v-if="canEdit">
              <AppIcon iconName="app-edit"></AppIcon>
            </el-button>
            <el-button type="primary" link @click.stop="deleteMemory(row)" v-if="canEdit">
              <AppIcon iconName="app-delete"></AppIcon>
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty :description="$t('common.noData')" />
        </template>
      </app-table>
    </el-card>

    <el-dialog
      :title="$t('views.longTermMemory.editTitle')"
      v-model="editDialogVisible"
      width="800px"
      align-center
      :close-on-click-modal="false"
      :close-on-press-escape="false"
    >
      <el-form label-position="top" ref="editFormRef" :model="editForm">
        <el-form-item :label="$t('views.longTermMemory.chatUser')">
          <span>{{ currentRow?.asker?.username || currentRow?.chat_user_id }}</span>
        </el-form-item>
        <el-form-item :label="$t('views.longTermMemory.memory')" prop="memory">
          <el-input
            v-model="editForm.memory"
            type="textarea"
            :rows="18"
            resize="vertical"
            :placeholder="$t('views.longTermMemory.memoryPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="editDialogVisible = false">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" :loading="submitLoading" @click="submitEdit">
            {{ $t('common.save') }}
          </el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      :title="$t('views.longTermMemory.addTitle')"
      v-model="createDialogVisible"
      width="800px"
      align-center
      :close-on-click-modal="false"
      :close-on-press-escape="false"
    >
      <el-form label-position="top" ref="createFormRef" :model="createForm">
        <el-form-item
          :label="$t('views.longTermMemory.chatUser')"
          prop="chat_user_id"
          :rules="[{ required: true, message: $t('views.longTermMemory.chatUserPlaceholder'), trigger: 'change' }]"
        >
          <el-select
            v-model="createForm.chat_user_id"
            filterable
            :loading="chatUserLoading"
            :placeholder="$t('views.longTermMemory.chatUserPlaceholder')"
            style="width: 100%"
          >
            <el-option
              v-for="item in chatUserList"
              :key="item.chat_user_id"
              :label="item.nick_name || item.username"
              :value="item.chat_user_id"
              :disabled="item.has_memory"
            >
              <span :class="{ 'text-disabled': item.has_memory }">
                {{ item.nick_name || item.username }}
              </span>
              <span v-if="item.has_memory" class="fl-right color-secondary">
                {{ $t('views.longTermMemory.hasMemory') }}
              </span>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item
          :label="$t('views.longTermMemory.memory')"
          prop="memory"
          :rules="[{ required: true, message: $t('views.longTermMemory.memoryPlaceholder'), trigger: 'blur' }]"
        >
          <el-input
            v-model="createForm.memory"
            type="textarea"
            :rows="18"
            resize="vertical"
            :placeholder="$t('views.longTermMemory.memoryPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="createDialogVisible = false">{{ $t('common.cancel') }}</el-button>
          <el-button type="primary" :loading="createLoading" @click="submitCreate">
            {{ $t('common.confirm') }}
          </el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script lang="ts" setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { MsgSuccess, MsgConfirm } from '@/utils/message'
import { datetimeFormat } from '@/utils/time'
import { t } from '@/locales'
import longTermMemoryApi from '@/api/application/long-term-memory'
import permissionMap from '@/permission'

const route = useRoute()
const router = useRouter()
const {
  params: { id },
} = route as any

const apiType = computed(() => {
  return route.path.includes('resource-management') ? 'systemManage' : 'workspace'
})
const canEdit = computed(() => {
  return permissionMap['application'][apiType.value].long_term_memory_edit(id)
})

const loading = ref(false)
const submitLoading = ref(false)
const search_type = ref('username')
const search_form = ref<any>({ username: '' })
const extractTimeRange = ref<[string, string] | null>(null)
const tableData = ref<any[]>([])
const paginationConfig = reactive({
  current_page: 1,
  page_size: 20,
  total: 0,
})

const editDialogVisible = ref(false)
const editFormRef = ref()
const editForm = reactive<{ memory: string }>({ memory: '' })
const currentRow = ref<any>(null)

const createDialogVisible = ref(false)
const createFormRef = ref()
const createForm = reactive<{ chat_user_id: string; memory: string }>({ chat_user_id: '', memory: '' })
const createLoading = ref(false)
const chatUserLoading = ref(false)
const chatUserList = ref<any[]>([])

// 长期记忆默认模板：四个章节，所有项标记为“暂无”
const DEFAULT_MEMORY_TEMPLATE = [
  '### 【偏好】交互偏好',
  '暂无',
  '',
  '### 【背景】用户背景',
  '暂无',
  '',
  '### 【约定】明确约定',
  '暂无',
  '',
  '### 【目标】当前目标',
  '暂无',
].join('\n')

function search_type_change() {
  search_form.value = { username: '' }
}

function getQuery() {
  const query: any = {}
  const value = search_form.value[search_type.value]
  if (value !== undefined && value !== null && value !== '') {
    query[search_type.value] = value
  }
  if (extractTimeRange.value && extractTimeRange.value.length === 2) {
    query.start_time = extractTimeRange.value[0]
    query.end_time = extractTimeRange.value[1]
  }
  return query
}

function getList() {
  return longTermMemoryApi
    .getLongTermMemoryPage(id as string, paginationConfig, getQuery(), loading)
    .then((res: any) => {
      tableData.value = res.data.records
      paginationConfig.total = res.data.total
    })
    .catch(() => {
      tableData.value = []
    })
}

function handleSearch() {
  paginationConfig.current_page = 1
  getList()
}

function handleSizeChange() {
  paginationConfig.current_page = 1
  getList()
}

function openEditDialog(row: any) {
  currentRow.value = row
  editForm.memory = row.memory || ''
  editDialogVisible.value = true
}

function handleRowClick(row: any) {
  if (!canEdit.value) return
  openEditDialog(row)
}

// 点击对话用户姓名，跳转到对话日志并按该用户名查询
function goToChatLog(row: any) {
  const username = row.asker?.username
  if (!username) return
  router.push({
    path: route.path.replace('long-term-memory', 'chat-log'),
    query: { username, search_type: 'username' },
  })
}

function submitEdit() {
  if (!currentRow.value) return
  submitLoading.value = true
  longTermMemoryApi
    .putLongTermMemory(id as string, currentRow.value.id, { memory: editForm.memory }, submitLoading)
    .then(() => {
      MsgSuccess(t('common.saveSuccess'))
      editDialogVisible.value = false
      getList()
    })
    .catch(() => {})
    .finally(() => {
      submitLoading.value = false
    })
}

function deleteMemory(row: any) {
  MsgConfirm(t('common.tip'), t('views.longTermMemory.deleteConfirm'), {
    confirmButtonText: t('common.confirm'),
    cancelButtonText: t('common.cancel'),
    type: 'warning',
  })
    .then(() => {
      longTermMemoryApi.delLongTermMemory(id as string, row.id, loading).then(() => {
        MsgSuccess(t('common.deleteSuccess'))
        getList()
      })
    })
    .catch(() => {})
}

function loadChatUserList() {
  chatUserLoading.value = true
  return longTermMemoryApi
    .getChatUserList(id as string, chatUserLoading)
    .then((res: any) => {
      chatUserList.value = res.data || []
    })
    .catch(() => {
      chatUserList.value = []
    })
}

function openCreateDialog() {
  createForm.chat_user_id = ''
  createForm.memory = DEFAULT_MEMORY_TEMPLATE
  createDialogVisible.value = true
  loadChatUserList()
}

function submitCreate() {
  createFormRef.value?.validate((valid: boolean) => {
    if (!valid) return
    createLoading.value = true
    longTermMemoryApi
      .postLongTermMemory(
        id as string,
        { chat_user_id: createForm.chat_user_id, memory: createForm.memory },
        createLoading,
      )
      .then(() => {
        MsgSuccess(t('common.createSuccess'))
        createDialogVisible.value = false
        getList()
      })
      .catch(() => {})
      .finally(() => {
        createLoading.value = false
      })
  })
}

onMounted(() => {
  getList()
})
</script>

<style lang="scss" scoped>
.table-memory {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.text-disabled {
  color: var(--el-text-color-disabled);
}

.row-clickable {
  :deep(.el-table__row) {
    cursor: pointer;
  }
}
</style>
