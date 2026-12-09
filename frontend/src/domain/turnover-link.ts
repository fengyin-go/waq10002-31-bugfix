import type { EntryRow } from '@/data/types'

/**
 * 班组交接 ↔ 阴极保护台账 的读数引用核对。
 *
 * 业务规则（来自验收场景）：
 * - 交接单只通过编号引用阴极保护旧读数（如东站 TO-P241 只引用 CATH-0003）。
 * - 同一旧号可能在两站各有一条记录（东站原记录 / 西站已确认同号），
 *   核对必须带上交接地点的站别，西站同号不能顶替东站。
 * - 东站 P24 值班员补记并复核的补记（CP-P771）在复核备注里注明补的是
 *   哪笔本站旧读数；只有「已复核 + 注明旧号 + 同站」的补记才有资格。
 * - 接班员必须先在阴极保护台账对该补记做确认（采用），交接单才能办结，
 *   回执留下实际采用的补记编号（CP-P771）。
 * - 内置练习样例（字段含「样例」或带 sample/seed 标记）、西站同号、
 *   尚未复核的补记都不能作为交接读数。
 * - 不引用任何读数编号的交接单（另一地点）走普通确认，不受本链路限制。
 */

const CODE_RE = /[A-Z]{2,6}-[A-Z0-9]+(?:-[A-Z0-9]+)*/g
const CATH_CODE_RE = /^CATH-/i
const CP_CODE_RE = /^CP-/i

export type LinkKind = 'plain' | 'blocked' | 'ready'

export interface TurnoverLinkDecision {
  kind: LinkKind
  turnoverCode: string
  /** 交接单引用的阴极保护旧号，如 CATH-0003 */
  oldRef?: string
  /** 交接地点规范化标签，如「东站 P24」 */
  stationLabel?: string
  /** 命中的本站旧记录 */
  oldRecord?: EntryRow
  /** 唯一合格的已复核补记 */
  supplement?: EntryRow
  supplementCode?: string
  /** blocked 时要展示并持久化到交接单上的原因 */
  reason?: string
}

export function rowCode(row: EntryRow): string {
  const code = row['登记编号'] ?? row['编号'] ?? row['读数编号']
  if (code !== undefined && code !== null && String(code).trim() !== '') {
    return String(code).trim()
  }
  return `#${row.id}`
}

/** 汇总一行里所有业务字段的文本（跳过框架字段），用于宽松识别引用与备注。 */
export function rowText(row: EntryRow): string {
  return Object.entries(row)
    .filter(([key]) => !['id', 'status', 'pending', 'abnormal'].includes(key))
    .map(([, value]) => (value === null || value === undefined ? '' : String(value)))
    .join(' ')
}

export function extractCodes(text: string): string[] {
  const matches = text.match(CODE_RE) ?? []
  return [...new Set(matches)]
}

export interface StationInfo {
  east: boolean
  west: boolean
  label: string
  points: string[]
}

export function stationInfo(text: string): StationInfo {
  const east = /东站|东[站区段]/.test(text)
  const west = /西站|西[站区段]/.test(text)
  const points = [...new Set((text.match(/P\s?\d{2,4}/g) ?? []).map((p) => p.replace(/\s+/g, '').toUpperCase()))]
  // 取站别词后紧邻的桩号（如「东站 P24」），避免把编号 TO-P241 里的 P241 当成桩号。
  const located = text.match(/(东站|西站|东[站区段]|西[站区段])[\s:：·\-]{0,6}(P\s?\d{2,4})?/i)
  let label = ''
  if (located) {
    const stationWord = located[1].startsWith('东') ? '东站' : '西站'
    const point = located[2] ? located[2].replace(/\s+/g, '').toUpperCase() : ''
    label = point ? `${stationWord} ${point}` : stationWord
  } else if (east && west) {
    label = '东西两站'
  } else if (east) {
    label = '东站'
  } else if (west) {
    label = '西站'
  }
  return { east, west, label, points }
}

/** 内置练习样例行：seed 的 CATH-0001..0003 等，字段含「样例N」。 */
export function isPracticeSample(row: EntryRow): boolean {
  if (row.sample === true || row.seed === true || row.practice === true || row.demo === true) {
    return true
  }
  return /样例/.test(rowText(row))
}

/**
 * 补记是否已经过值班员复核。
 * 明确写着「尚未复核 / 未复核 / 待复核 / 复核待定」的，即使状态字段被普通流转
 * 改成已确认，也仍然不算已复核。
 */
export function isReviewedSupplement(row: EntryRow): boolean {
  if (row.reviewed === true || row.isReviewed === true || row['复核状态'] === '已复核') {
    return true
  }
  const text = rowText(row)
  if (/尚未复核|未复核|待复核|复核中|复核待定|待审核|未审核/.test(text)) {
    return false
  }
  if (/已复核|复核通过|复核完成|完成复核|已完成复核|复核无误|审核通过|已审核|核对通过|复核结论/.test(text)) {
    return true
  }
  const status = String(row.status ?? '')
  return status === '已确认' || status === '已复核' || status === '复核通过' || status === '复核完成'
}

export function isAdopted(row: EntryRow): boolean {
  return row.adopted === true || row['已采用'] === true || Boolean(row.adoptedAt)
}

function stationCompatible(candidateText: string, turnoverStation: StationInfo): boolean {
  if (!turnoverStation.east && !turnoverStation.west) return true
  const candidate = stationInfo(candidateText)
  if (turnoverStation.east && turnoverStation.west) return true
  if (turnoverStation.east) {
    // 东站交接：候选必须落在东站，且不能是只属于西站的记录。
    return candidate.east && !candidate.west
  }
  return candidate.west && !candidate.east
}

function makeBlocked(
  turnoverRow: EntryRow,
  reason: string,
  extra: Partial<TurnoverLinkDecision> = {},
): TurnoverLinkDecision {
  return {
    kind: 'blocked',
    turnoverCode: rowCode(turnoverRow),
    reason,
    ...extra,
  }
}

/**
 * 核对一张班组交接单的「确认记录」动作应当如何落地。
 * 纯函数：不读写存储，便于单元测试与本地服务复用。
 */
export function resolveTurnoverLink(
  turnoverRow: EntryRow,
  cathodicRows: EntryRow[],
): TurnoverLinkDecision {
  const turnoverCode = rowCode(turnoverRow)
  const toText = rowText(turnoverRow)
  const toStation = stationInfo(toText)
  const codes = extractCodes(toText)
  const oldRef = codes.find((code) => CATH_CODE_RE.test(code))

  // 不引用阴极保护读数的交接（如另一地点的常规交接）：照常办理。
  if (!oldRef) {
    return { kind: 'plain', turnoverCode }
  }

  const stationLabel = toStation.label || '交接地点'
  const realRows = cathodicRows.filter((row) => !isPracticeSample(row))

  // 1) 找同一旧号、同一站别的本站原记录（以台账登记编号为准；西站同号在此被排除）。
  const oldMatches = realRows.filter((row) => {
    const sameNumber = rowCode(row) === oldRef
    return sameNumber && stationCompatible(rowText(row), toStation)
  })

  if (oldMatches.length === 0) {
    return makeBlocked(
      turnoverRow,
      `交接单 ${turnoverCode} 引用的${stationLabel}旧读数 ${oldRef} 在阴极保护台账中没有对得上的本站原记录；` +
        `西站同号读数、练习样例或其他地点记录都不能顶替，请核对读数编号与交接地点。`,
      { oldRef, stationLabel: toStation.label || undefined },
    )
  }
  const oldRecord = oldMatches[0]

  // 2) 找「已复核、备注注明补的是这笔旧读数、同站」的补记。
  const supplements = realRows.filter((row) => {
    const code = rowCode(row)
    if (code === oldRef) return false // 旧号原记录本身不是补记
    const text = rowText(row)
    if (!isReviewedSupplement(row)) return false
    if (!text.includes(oldRef)) return false // 复核记录必须注明补的是这笔旧读数
    if (!stationCompatible(text, toStation)) return false
    const looksLikeSupplement = CP_CODE_RE.test(code) || /补记|补测|补充读数/.test(text)
    return looksLikeSupplement
  })

  if (supplements.length === 0) {
    return makeBlocked(
      turnoverRow,
      `交接单 ${turnoverCode} 引用${stationLabel}旧读数 ${oldRef}，但阴极保护台账中没有该笔旧读数对应的、` +
        `已复核且注明补记关系的本站补记；西站同号 ${oldRef}、阴极保护练习样例或尚未复核的补记都不能顶上。`,
      { oldRef, stationLabel: toStation.label || undefined, oldRecord },
    )
  }

  // 验收档中本站唯一合格补记即 CP-P771；多条时优先已采用者，否则取第一条。
  const supplement =
    supplements.find((row) => isAdopted(row)) ?? supplements[0]
  const supplementCode = rowCode(supplement)

  // 3) 接班员尚未单独采用这笔补记：原单保持待确认，原因要能重开看到。
  if (!isAdopted(supplement)) {
    return makeBlocked(
      turnoverRow,
      `交接单 ${turnoverCode} 引用${stationLabel}旧读数 ${oldRef}；本站唯一已复核补记 ${supplementCode} ` +
        `的复核记录已注明它补的是这笔旧读数，但接班员尚未核对采用。请先在「阴极保护」台账打开 ${supplementCode} ` +
        `并点击「确认记录」完成采用，再回到本交接单（${turnoverCode}）办理确认。`,
      {
        oldRef,
        stationLabel: toStation.label || undefined,
        oldRecord,
        supplement,
        supplementCode,
      },
    )
  }

  // 4) 已采用：交接单办结，回执锁定实际采用的补记编号。
  return {
    kind: 'ready',
    turnoverCode,
    oldRef,
    stationLabel: toStation.label || undefined,
    oldRecord,
    supplement,
    supplementCode,
  }
}

/**
 * 阴极保护行的「确认记录」是否是在为某张待确认交接单采用补记。
 * 返回对应的交接单编号；普通阴极保护记录返回 null（走普通状态流转）。
 */
export function adoptionTargetForCathodic(
  cathodicRow: EntryRow,
  turnoverRows: EntryRow[],
): string | null {
  if (isPracticeSample(cathodicRow)) return null
  const text = rowText(cathodicRow)
  const refs = extractCodes(text).filter((code) => CATH_CODE_RE.test(code))
  if (refs.length === 0) return null
  const rowStation = stationInfo(text)
  for (const turnover of turnoverRows) {
    if (String(turnover.status) === '已确认') continue
    const decision = resolveTurnoverLink(turnover, [cathodicRow])
    if (decision.kind === 'plain') continue
    // 该交接单引用的旧号必须正是本行注明的旧号，且站别相容。
    if (decision.oldRef && refs.includes(decision.oldRef) && stationCompatible(text, stationInfo(rowText(turnover)))) {
      return rowCode(turnover)
    }
  }
  return null
}

/** 构造交接回执上要落盘的字段（仅在 decision.kind === 'ready' 时调用）。 */
export function buildReceipt(
  decision: TurnoverLinkDecision,
  nowIso: string,
): Record<string, string> {
  return {
    receiptNo: `RCPT-${decision.turnoverCode}`,
    receiptReadingId: decision.supplementCode ?? '',
    receiptOldRef: decision.oldRef ?? '',
    receiptStation: decision.stationLabel ?? '',
    receiptConfirmedAt: nowIso,
  }
}
