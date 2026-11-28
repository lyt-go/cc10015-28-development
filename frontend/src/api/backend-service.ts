import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export async function fetchSnapshot(key: string): Promise<Record<string, any>> {
  const response = await request(`/api/snapshot/${key}`)
  if (!response.ok) throw new Error('跨模块快照读取失败')
  return await response.json()
}

// ============================================================
// 送检交割：整批封包、出箱件号、退运、箱单、凭件号签收
// ============================================================
export type DeliveryPackage = {
  id: number
  封包编号: string
  目的实验室: string
  库管员: string
  封包日期: string
  出箱日期: string | null
  箱单版本: number
  打印次数: number
  status: string
  abnormal: boolean
}

export type DeliveryActionResult = {
  ok: boolean
  message: string
  entry?: Record<string, any>
}

export async function listDeliveryPackages(
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/sample-delivery/packages?${query}`)
  if (!response.ok) throw new Error('送检交割箱单读取失败')
  return await response.json()
}

export async function createDeliveryPackage(values: {
  目的实验室: string
  库管员: string
  样品编号列表: string[]
  备注说明?: string
}): Promise<DeliveryActionResult> {
  const response = await request('/api/sample-delivery/packages', {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

async function postDelivery(path: string, body?: unknown): Promise<DeliveryActionResult | Record<string, any>> {
  const response = await request(`/api/sample-delivery${path}`, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return await response.json()
}

export const withdrawDeliveryItem = (id: number, body: unknown) =>
  postDelivery(`/packages/${id}/withdraw`, body) as Promise<DeliveryActionResult>

export const confirmDispatch = (id: number) =>
  postDelivery(`/packages/${id}/dispatch`) as Promise<DeliveryActionResult>

export const registerDeliveryReturn = (id: number, body: unknown) =>
  postDelivery(`/packages/${id}/returns`, body) as Promise<DeliveryActionResult>

export const archiveDeliveryPackage = (id: number) =>
  postDelivery(`/packages/${id}/archive`) as Promise<DeliveryActionResult>

export const printDeliveryManifest = (id: number) =>
  postDelivery(`/packages/${id}/manifest/print`)

export async function deliveryPackageProgress(id: number): Promise<Record<string, any>> {
  const response = await request(`/api/sample-delivery/packages/${id}/progress`)
  if (!response.ok) throw new Error('箱单进度读取失败')
  return await response.json()
}

export async function trackDeliveryPiece(pieceNo: string): Promise<Record<string, any>> {
  const response = await request(`/api/sample-delivery/pieces/${encodeURIComponent(pieceNo)}`)
  if (!response.ok) throw new Error('交割件号追踪失败')
  return await response.json()
}

export const receiveDeliveryPiece = (body: unknown) =>
  postDelivery('/receive', body) as Promise<DeliveryActionResult>

export const receiveForAnalysis = (requestId: number, body: unknown) =>
  postDelivery(`/analysis-requests/${requestId}/receive`, body) as Promise<DeliveryActionResult>

export async function lookupPieceForAnalysis(
  requestId: number,
  pieceNo: string,
  lab: string,
): Promise<Record<string, any>> {
  const query = new URLSearchParams({ lab }).toString()
  const response = await request(
    `/api/sample-delivery/analysis-requests/${requestId}/pieces/${encodeURIComponent(pieceNo)}?${query}`,
  )
  if (!response.ok) throw new Error('件号查询失败')
  return await response.json()
}
