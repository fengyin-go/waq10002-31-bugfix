import { MODULE_BY_KEY } from '@/data/modules'
import { allRows, listRows, resetRows, saveRows } from '@/data/local-store'
import type { ActionResult, EntryRow, ModuleMeta, OverviewResult, PageResult } from '@/data/types'
import { domainFor } from '@/domain'
import {
  adoptionTargetForCathodic,
  buildReceipt,
  isPracticeSample,
  isReviewedSupplement,
  resolveTurnoverLink,
  rowCode,
} from '@/domain/turnover-link'

// 会写进数据的「往回走」动作：命中就把这条记录标成异常态，看板上能一眼看出来。
const NEGATIVE_ACTIONS = ['撤回', '撤销', '作废', '拒绝', '驳回', '停用', '忽略', '下线', '回滚']

export function moduleMeta(key: string): ModuleMeta {
  const meta = MODULE_BY_KEY.get(key)
  if (!meta) {
    throw new Error(`没有登记名为 ${key} 的业务模块`)
  }
  return meta
}

export function filterRows(rows: EntryRow[], filters: Record<string, string>): EntryRow[] {
  const pairs = Object.entries(filters).filter(([, value]) => value.trim() !== '')
  if (pairs.length === 0) {
    return rows
  }
  return rows.filter((row) =>
    pairs.every(([field, value]) => String(row[field] ?? '').includes(value.trim())),
  )
}

export function listEntries(key: string, filters: Record<string, string> = {}): PageResult {
  const matched = filterRows(listRows(key), filters)
  return { items: matched, total: matched.length, page: 1, size: matched.length }
}

export function createEntry(key: string, values: Record<string, string>): ActionResult {
  const meta = moduleMeta(key)
  const missing = domainFor(key).validate(values)
  if (missing.length) {
    return { ok: false, message: `缺少必填字段：${missing.join('、')}` }
  }
  const rows = listRows(key)
  const id = Math.max(0, ...rows.map((row) => Number(row.id) || 0)) + 1
  const entry: EntryRow = {
    id,
    ...Object.fromEntries(meta.fields.map((field) => [field, values[field]?.trim() ?? ''])),
    status: meta.statuses[0],
    pending: true,
    abnormal: false,
  }
  saveRows(key, [...rows, entry])
  return { ok: true, message: `${meta.entity}已登记` }
}

function genericTransition(key: string, id: number, action: string): ActionResult {
  const meta = moduleMeta(key)
  const target = domainFor(key).actionTarget(action)
  if (!target) {
    return { ok: false, message: `${meta.entity}没有登记「${action}」这个动作` }
  }
  const rows = listRows(key)
  const index = rows.findIndex((row) => Number(row.id) === id)
  if (index < 0) {
    return { ok: false, message: `没有找到编号为 ${id} 的${meta.entity}` }
  }
  const hold = meta.hold
  if (hold && action === hold.action) {
    const link = rows[index][hold.match_field]
    if (!link || listRows(hold.source).some(row => row[hold.match_field] === link && row.status === hold.source_status)) {
      return { ok: false, message: hold.message }
    }
  }
  const lastStatus = meta.statuses[meta.statuses.length - 1]
  const updated: EntryRow = {
    ...rows[index],
    status: target,
    pending: target !== lastStatus && target !== '已确认',
    abnormal: NEGATIVE_ACTIONS.some((verb) => action.startsWith(verb)),
  }
  const next = [...rows]
  next[index] = updated
  saveRows(key, next)
  return { ok: true, message: `${meta.entity}已${action}，当前状态「${target}」` }
}

/**
 * 阴极保护「确认记录」：除普通状态流转外，若该行是某张待确认交接单引用的
 * 已复核补记（如 CP-P771 补东站 TO-P241 的 CATH-0003），本次点击即接班员
 * 的核对采用，落 adopted 标记，交接单随后才能凭 CP-P771 办结。
 */
function confirmCathodicRow(id: number): ActionResult {
  const meta = moduleMeta('cathodic')
  const rows = listRows('cathodic')
  const index = rows.findIndex((row) => Number(row.id) === id)
  if (index < 0) {
    return { ok: false, message: `没有找到编号为 ${id} 的阴极保护记录` }
  }
  const current = rows[index]
  const wasReviewed = isReviewedSupplement(current)
  const isSample = isPracticeSample(current)

  const updated: EntryRow = {
    ...current,
    status: meta.actionTargets['确认记录'] ?? '已确认',
    pending: false,
    abnormal: false,
  }

  let adoptedBy: string | null = null
  if (!isSample && wasReviewed) {
    adoptedBy = adoptionTargetForCathodic(current, listRows('turnover'))
    if (adoptedBy) {
      const nowIso = new Date().toISOString()
      updated.adopted = true
      updated.adoptedAt = current.adoptedAt ?? nowIso
      updated.adoptedBy = adoptedBy
    }
  }

  const next = [...rows]
  next[index] = updated
  saveRows('cathodic', next)

  const code = rowCode(current)
  if (adoptedBy) {
    return { ok: true, message: `阴极保护补记 ${code} 已核对采用，并关联交接单 ${adoptedBy}` }
  }
  return { ok: true, message: `阴极保护记录 ${code} 已确认，当前状态「已确认」` }
}

/**
 * 班组交接「确认记录」：先做读数引用核对。
 * - 不引用读数的交接：普通确认，照常办理。
 * - 引用旧号但补记尚未采用：原单保持待确认，原因持久化到行上（重开可见）。
 * - 合格补记已采用：原单办结，回执锁定实际采用的补记编号；重复提交只生效一次。
 */
function confirmTurnoverRow(id: number): ActionResult {
  const rows = listRows('turnover')
  const index = rows.findIndex((row) => Number(row.id) === id)
  if (index < 0) {
    return { ok: false, message: `没有找到编号为 ${id} 的班组交接` }
  }
  const current = rows[index]
  const code = rowCode(current)

  // 幂等：已办结的交接单重复点击确认，不再产生任何新回执或时间戳。
  if (String(current.status) === '已确认') {
    const adopted = current.receiptReadingId ? `，回执采用读数 ${String(current.receiptReadingId)}` : ''
    return { ok: true, message: `班组交接 ${code} 已确认${adopted}；重复提交只生效一次` }
  }

  const decision = resolveTurnoverLink(current, listRows('cathodic'))

  if (decision.kind === 'plain') {
    const result = genericTransition('turnover', id, '确认记录')
    if (result.ok) {
      // 无读数引用的常规交接不应残留阻塞原因。
      const latest = listRows('turnover')
      const latestIndex = latest.findIndex((row) => Number(row.id) === id)
      if (latestIndex >= 0 && latest[latestIndex].blockReason) {
        const cleared = [...latest]
        cleared[latestIndex] = { ...cleared[latestIndex], blockReason: '' }
        saveRows('turnover', cleared)
      }
      result.message = `班组交接 ${code} 已确认（本单不引用读数，按常规交接办理）`
    }
    return result
  }

  if (decision.kind === 'blocked') {
    // 把原因落到原交接台账行上：刷新 / 重开后仍能看到为什么不能确认。
    const persisted: EntryRow = {
      ...current,
      blockReason: decision.reason ?? '读数引用核对未通过',
      blockReasonAt: new Date().toISOString(),
    }
    const next = [...rows]
    next[index] = persisted
    saveRows('turnover', next)
    return { ok: false, message: decision.reason ?? '读数引用核对未通过' }
  }

  // ready：采用合格补记，原单办成并留下 CP-P771 回执。
  const nowIso = new Date().toISOString()
  const receipt = buildReceipt(decision, nowIso)
  const completed: EntryRow = {
    ...current,
    status: '已确认',
    pending: false,
    abnormal: false,
    blockReason: '',
    blockReasonAt: '',
    ...receipt,
  }
  const next = [...rows]
  next[index] = completed
  saveRows('turnover', next)

  // 回执与阴极保护原记录对得上：确保被采用的补记带采用标记并指回原交接单。
  if (decision.supplement) {
    const cathRows = listRows('cathodic')
    const cIndex = cathRows.findIndex((row) => Number(row.id) === Number(decision.supplement?.id))
    if (cIndex >= 0) {
      const cathNext = [...cathRows]
      cathNext[cIndex] = {
        ...cathRows[cIndex],
        adopted: true,
        adoptedAt: cathRows[cIndex].adoptedAt ?? nowIso,
        adoptedBy: decision.turnoverCode,
      }
      saveRows('cathodic', cathNext)
    }
  }

  return {
    ok: true,
    message: `班组交接 ${code} 已确认，回执采用补记读数 ${decision.supplementCode}（对应旧读数 ${decision.oldRef}）`,
  }
}

export function runAction(key: string, id: number, action: string): ActionResult {
  if (key === 'turnover' && action === '确认记录') {
    return confirmTurnoverRow(id)
  }
  if (key === 'cathodic' && action === '确认记录') {
    return confirmCathodicRow(id)
  }
  return genericTransition(key, id, action)
}

export function resetModule(key: string): PageResult {
  resetRows(key)
  return listEntries(key)
}

function csvCell(value: unknown): string {
  let text = value === null || value === undefined ? '' : String(value)
  if (/^[=+@-]/.test(text)) text = `'${text}`
  return `"${text.replace(/"/g, '""')}"`
}

export function exportEntries(
  key: string,
  filters: Record<string, string> = {},
): { filename: string; content: string } {
  const meta = moduleMeta(key)
  const header = ['id', ...meta.fields, 'status']
  const lines = [header.map(csvCell).join(',')]
  for (const row of filterRows(listRows(key), filters)) {
    lines.push([row.id, ...meta.fields.map((field) => row[field] ?? ''), row.status].map(csvCell).join(','))
  }
  return { filename: `${meta.key}.csv`, content: `\uFEFF${lines.join('\n')}` }
}

export function downloadEntries(key: string, filters: Record<string, string> = {}): void {
  const { filename, content } = exportEntries(key, filters)
  const blob = new Blob([content], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export function loadOverview(): OverviewResult {
  const rows = allRows()
  const modules = [...MODULE_BY_KEY.values()].map((meta) => {
    const entries = rows[meta.key] ?? []
    return {
      name: meta.name,
      created: entries.length,
      pending: entries.filter((row) => row.pending).length,
      abnormal: entries.filter((row) => row.abnormal).length,
    }
  })
  const cards = [
    { label: '业务模块', value: modules.length },
    { label: '登记总量', value: modules.reduce((sum, item) => sum + item.created, 0) },
    { label: '待处理', value: modules.reduce((sum, item) => sum + item.pending, 0) },
    { label: '异常量', value: modules.reduce((sum, item) => sum + item.abnormal, 0) },
  ]
  return { cards, modules }
}


export function getOverview() {
  const all = allRows()
  const segments = all['segment'] || []
  const findings = all['finding'] || []
  const repairs = all['repair'] || []
  const pendingFindings = findings.filter(f => f.pending).length
  const pendingRepairs = repairs.filter(r => r.pending).length
  return {
    totalSegments: segments.length,
    confirmedSegments: segments.filter(s => s.status === '已确认').length,
    pendingFindings,
    pendingRepairs,
  }
}
