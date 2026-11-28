/** 审核委托 API：委托发起/结束、审核待办、审核签结。 */
import { request } from './client'

const BASE = '/api/exhibition'

export interface DelegationRow {
  id: number
  委托编号: string
  展位编号: string
  design_id: number
  原审核人: string
  受托审核人: string
  委托操作人: string
  状态: string
  委托原因: string
  委托时间: number
  结束时间: number | null
}

export interface ReviewTodoRow {
  id: number
  审核任务编号: string
  design_id: number
  展位编号: string
  审核人: string
  生成来源: string
  状态: string
  失效原因: string
  delegation_id: number | null
}

export interface SignoffRow {
  id: number
  签结编号: string
  design_id: number
  展位编号: string
  审核人: string
  审核结论: string
  delegation_id: number | null
  状态: string
  签结时间: number
}

async function readJson<T>(response: Response): Promise<T> {
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(payload?.detail ?? '接口请求失败')
  }
  return payload as T
}

export async function fetchDelegations(status?: string): Promise<{ items: DelegationRow[]; total: number; active_count: number }> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  return readJson(await request(`${BASE}/delegations${query}`))
}

export async function createDelegation(input: {
  booth_no: string
  design_id: number
  delegate: string
  operator: string
  reason?: string
}): Promise<Record<string, unknown>> {
  const response = await request(`${BASE}/delegations`, {
    method: 'POST',
    body: JSON.stringify(input),
  })
  return readJson(response)
}

export async function endDelegation(
  id: number,
  operator: string,
  reason = '',
): Promise<Record<string, unknown>> {
  const response = await request(`${BASE}/delegations/${id}/end`, {
    method: 'POST',
    body: JSON.stringify({ operator, reason }),
  })
  return readJson(response)
}

export async function fetchReviewTodos(reviewer?: string): Promise<{ items: ReviewTodoRow[]; total: number; pending_count: number }> {
  const query = reviewer ? `?reviewer=${encodeURIComponent(reviewer)}` : ''
  return readJson(await request(`${BASE}/review-todos${query}`))
}

export async function fetchSignoffs(boothNo?: string): Promise<{ items: SignoffRow[]; total: number }> {
  const query = boothNo ? `?booth_no=${encodeURIComponent(boothNo)}` : ''
  return readJson(await request(`${BASE}/review-signoffs${query}`))
}
