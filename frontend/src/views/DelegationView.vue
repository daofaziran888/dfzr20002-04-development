<template>
  <section class="page" data-module="review-delegation">
    <header class="page-head">
      <div>
        <h2>审核委托</h2>
        <p class="page-desc">
          负责人把指定展位及方案的审核权临时交给受托审核人；委托生效后原审核人待办失效，
          审核签结是搭建物料领料的唯一凭据。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="refresh" type="button" @click="reloadAll">刷新</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">生效中委托</span>
        <strong class="stat-value">{{ activeCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待处理审核</span>
        <strong class="stat-value">{{ pendingTodoCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">有效签结</span>
        <strong class="stat-value">{{ validSignoffCount }}</strong>
      </article>
    </div>

    <form class="filter-bar" data-testid="delegation-form" @submit.prevent="submitDelegation">
      <label class="filter-item">
        <span>展位</span>
        <select v-model="form.boothNo" data-testid="form-booth" required>
          <option value="" disabled>选择展位</option>
          <option v-for="booth in booths" :key="String(booth.id)" :value="String(booth['展位编号'])">
            {{ booth['展位编号'] }}
          </option>
        </select>
      </label>
      <label class="filter-item">
        <span>方案</span>
        <select v-model.number="form.designId" data-testid="form-design" required>
          <option :value="0" disabled>选择方案</option>
          <option v-for="design in boothDesigns" :key="String(design.id)" :value="Number(design.id)">
            {{ design['登记编号'] }}（{{ design['备注说明'] }} · {{ design.status }}）
          </option>
        </select>
      </label>
      <label class="filter-item">
        <span>受托审核人</span>
        <input v-model="form.delegate" data-testid="form-delegate" placeholder="如：审核员乙" required />
      </label>
      <label class="filter-item">
        <span>委托操作人</span>
        <input v-model="form.operator" data-testid="form-operator" placeholder="负责人" required />
      </label>
      <label class="filter-item">
        <span>委托原因</span>
        <input v-model="form.reason" data-testid="form-reason" placeholder="选填" />
      </label>
      <button class="btn primary" data-testid="form-submit" type="submit" :disabled="submitting">
        {{ submitting ? '提交中…' : '发起委托' }}
      </button>
    </form>
    <p v-if="errorMessage" class="error-text" data-testid="delegation-error">{{ errorMessage }}</p>

    <h3 class="section-title">委托单</h3>
    <table class="data-table" data-testid="delegation-table">
      <thead>
        <tr>
          <th>委托编号</th>
          <th>展位</th>
          <th>方案ID</th>
          <th>原审核人</th>
          <th>受托审核人</th>
          <th>状态</th>
          <th>委托原因</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in delegations" :key="String(row.id)" :data-status="row.状态">
          <td>{{ row.委托编号 }}</td>
          <td>{{ row.展位编号 }}</td>
          <td>{{ row.design_id }}</td>
          <td>{{ row.原审核人 }}</td>
          <td>{{ row.受托审核人 }}</td>
          <td>{{ row.状态 }}</td>
          <td>{{ row.委托原因 || '—' }}</td>
          <td class="row-actions">
            <button
              v-if="row.状态 === '生效中'"
              class="link"
              type="button"
              :data-testid="`end-${row.id}`"
              @click="closeDelegation(row)"
            >
              结束委托
            </button>
            <span v-else>—</span>
          </td>
        </tr>
        <tr v-if="!delegations.length">
          <td colspan="8" class="empty-state">暂无委托记录</td>
        </tr>
      </tbody>
    </table>

    <h3 class="section-title">审核待办</h3>
    <table class="data-table" data-testid="todo-table">
      <thead>
        <tr>
          <th>任务编号</th>
          <th>展位</th>
          <th>方案ID</th>
          <th>审核人</th>
          <th>来源</th>
          <th>状态</th>
          <th>失效原因</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="todo in todos" :key="String(todo.id)" :data-status="todo.状态">
          <td>{{ todo.审核任务编号 }}</td>
          <td>{{ todo.展位编号 }}</td>
          <td>{{ todo.design_id }}</td>
          <td>{{ todo.审核人 }}</td>
          <td>{{ todo.生成来源 }}</td>
          <td>{{ todo.状态 }}</td>
          <td>{{ todo.失效原因 || '—' }}</td>
        </tr>
        <tr v-if="!todos.length">
          <td colspan="7" class="empty-state">暂无审核待办</td>
        </tr>
      </tbody>
    </table>

    <h3 class="section-title">审核签结（领料凭据）</h3>
    <table class="data-table" data-testid="signoff-table">
      <thead>
        <tr>
          <th>签结编号</th>
          <th>展位</th>
          <th>方案ID</th>
          <th>审核人</th>
          <th>审核结论</th>
          <th>状态</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="signoff in signoffs" :key="String(signoff.id)" :data-status="signoff.状态">
          <td>{{ signoff.签结编号 }}（id: {{ signoff.id }}）</td>
          <td>{{ signoff.展位编号 }}</td>
          <td>{{ signoff.design_id }}</td>
          <td>{{ signoff.审核人 }}</td>
          <td>{{ signoff.审核结论 }}</td>
          <td>{{ signoff.状态 }}</td>
        </tr>
        <tr v-if="!signoffs.length">
          <td colspan="6" class="empty-state">暂无审核签结</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  createDelegation,
  endDelegation,
  fetchDelegations,
  fetchReviewTodos,
  fetchSignoffs,
  type DelegationRow,
  type ReviewTodoRow,
  type SignoffRow,
} from '@/api/delegation-client'
import type { EntryRow } from '@/data/types'

const booths = ref<EntryRow[]>([])
const designs = ref<EntryRow[]>([])
const delegations = ref<DelegationRow[]>([])
const todos = ref<ReviewTodoRow[]>([])
const signoffs = ref<SignoffRow[]>([])
const errorMessage = ref('')
const submitting = ref(false)

const form = ref({
  boothNo: '',
  designId: 0,
  delegate: '',
  operator: '',
  reason: '',
})

const boothDesigns = computed(() =>
  designs.value.filter((row) => String(row['备注说明']) === form.value.boothNo),
)
const activeCount = computed(() => delegations.value.filter((row) => row.状态 === '生效中').length)
const pendingTodoCount = computed(() => todos.value.filter((row) => row.状态 === '待处理').length)
const validSignoffCount = computed(() => signoffs.value.filter((row) => row.状态 === '有效').length)

async function reloadAll() {
  errorMessage.value = ''
  try {
    const [boothPage, designPage, delegationPage, todoPage, signoffPage] = await Promise.all([
      listEntries('booth'),
      listEntries('design'),
      fetchDelegations(),
      fetchReviewTodos(),
      fetchSignoffs(),
    ])
    booths.value = boothPage.items
    designs.value = designPage.items
    delegations.value = delegationPage.items
    todos.value = todoPage.items
    signoffs.value = signoffPage.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '委托数据读取失败'
  }
}

async function submitDelegation() {
  submitting.value = true
  errorMessage.value = ''
  try {
    await createDelegation({
      booth_no: form.value.boothNo,
      design_id: form.value.designId,
      delegate: form.value.delegate.trim(),
      operator: form.value.operator.trim(),
      reason: form.value.reason.trim(),
    })
    form.value = { boothNo: '', designId: 0, delegate: '', operator: '', reason: '' }
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发起委托失败'
  } finally {
    submitting.value = false
  }
}

async function closeDelegation(row: DelegationRow) {
  errorMessage.value = ''
  const operator = window.prompt(`结束委托「${row.委托编号}」，请输入操作人`, row.委托操作人)
  if (operator === null) return
  try {
    await endDelegation(row.id, operator.trim())
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '结束委托失败'
  }
}

onMounted(reloadAll)
</script>
