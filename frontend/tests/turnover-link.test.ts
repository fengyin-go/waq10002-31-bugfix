import { describe, it, expect } from 'vitest'
import {
  resolveTurnoverLink,
  adoptionTargetForCathodic,
  isPracticeSample,
  isReviewedSupplement,
  rowCode,
  buildReceipt,
} from '@/domain/turnover-link'
import type { EntryRow } from '@/data/types'

function cathRow(over: Partial<EntryRow> & { id: number; 登记编号: string }): EntryRow {
  return {
    status: '已确认',
    pending: false,
    abnormal: false,
    保护点位: '',
    电位读数: '',
    测量时刻: '',
    负责人: '',
    生效版本: '',
    附注: '',
    ...over,
  } as EntryRow
}

function turnoverRow(over: Partial<EntryRow> & { id: number; 登记编号: string }): EntryRow {
  return {
    status: '待确认',
    pending: true,
    abnormal: false,
    交班人员: '',
    接班人员: '',
    交接地点: '',
    负责人: '',
    生效版本: '',
    附注: '',
    ...over,
  } as EntryRow
}

// 任务试验档：同一个旧号 CATH-0003 两站都有记载
const eastOld = cathRow({
  id: 101,
  登记编号: 'CATH-0003',
  保护点位: '东站 P24 阴极保护桩',
  附注: '东站 P24 旧读数 CATH-0003，本站历史台账原记录',
})
const westOld = cathRow({
  id: 102,
  登记编号: 'CATH-0003',
  保护点位: '西站 P17 阴极保护桩',
  附注: '西站 P17 同号读数 CATH-0003，西站已确认台账',
})
const cp771 = cathRow({
  id: 103,
  登记编号: 'CP-P771',
  保护点位: '东站 P24 补测点',
  status: '已确认',
  附注: '本班补记并复核：本笔补记补的是东站 P24 这笔旧读数 CATH-0003；复核结论：通过',
})
const cp772Unreviewed = cathRow({
  id: 104,
  登记编号: 'CP-P772',
  保护点位: '东站 P24 补测点二',
  status: '待确认',
  pending: true,
  附注: '东站 P24 补记 CATH-0003，尚未复核',
})
const leakedSample = cathRow({
  id: 3,
  登记编号: 'CATH-0003',
  保护点位: '阴极保护样例3',
  电位读数: '阴极保护样例3',
  测量时刻: '阴极保护样例3',
  负责人: '阴极保护样例3',
  生效版本: '阴极保护样例3',
  附注: '阴极保护样例3',
})
const toP241 = turnoverRow({
  id: 301,
  登记编号: 'TO-P241',
  交接地点: '东站 P24',
  附注: '东站 P24 班组交接，读数引用旧号 CATH-0003',
})
const otherTurnover = turnoverRow({
  id: 302,
  登记编号: 'TO-OTHER-09',
  交接地点: '北站 K3 阀室',
  附注: '另一地点交接，不引用任何阴极保护读数',
})

describe('阴极保护 / 班组交接读数引用核对', () => {
  it('不引用读数的交接单直接走普通确认', () => {
    const decision = resolveTurnoverLink(otherTurnover, [eastOld, westOld, cp771])
    expect(decision.kind).toBe('plain')
    expect(decision.turnoverCode).toBe('TO-OTHER-09')
  })

  it('CP-P771 未采用时，TO-P241 首次确认被阻断并指明原因与补记编号', () => {
    const decision = resolveTurnoverLink(toP241, [eastOld, westOld, cp771, cp772Unreviewed, leakedSample])
    expect(decision.kind).toBe('blocked')
    expect(decision.oldRef).toBe('CATH-0003')
    expect(decision.supplementCode).toBe('CP-P771')
    expect(decision.reason).toContain('CP-P771')
    expect(decision.reason).toContain('采用')
    // 旧记录必须选中东站那笔，而不是西站同号
    expect(decision.oldRecord?.id).toBe(101)
  })

  it('西站同号不能顶替东站旧读数', () => {
    const decision = resolveTurnoverLink(toP241, [westOld, cp771])
    // 没有东站旧记录 -> blocked（即使有 CP-P771 备注东站）
    expect(decision.kind).toBe('blocked')
    expect(decision.reason).toContain('本站原记录')
  })

  it('练习样例行被识别且不能作为读数或补记', () => {
    expect(isPracticeSample(leakedSample)).toBe(true)
    expect(isPracticeSample(eastOld)).toBe(false)
    const decision = resolveTurnoverLink(toP241, [leakedSample])
    expect(decision.kind).toBe('blocked')
    expect(decision.reason).toContain('CATH-0003')
  })

  it('尚未复核的 CP-P772 没有资格顶替 CP-P771', () => {
    expect(isReviewedSupplement(cp772Unreviewed)).toBe(false)
    expect(isReviewedSupplement(cp771)).toBe(true)
    const decision = resolveTurnoverLink(toP241, [eastOld, westOld, cp772Unreviewed, leakedSample])
    expect(decision.kind).toBe('blocked')
    expect(decision.reason).toContain('已复核')
  })

  it('CP-P771 被接班员采用后，TO-P241 可办结且回执锁定 CP-P771', () => {
    const adopted = { ...cp771, adopted: true, adoptedAt: '2026-12-09T01:00:00.000Z', adoptedBy: 'TO-P241' }
    const decision = resolveTurnoverLink(toP241, [eastOld, westOld, adopted, cp772Unreviewed])
    expect(decision.kind).toBe('ready')
    expect(decision.supplementCode).toBe('CP-P771')
    expect(decision.oldRef).toBe('CATH-0003')
    const receipt = buildReceipt(decision, '2026-12-09T01:05:00.000Z')
    expect(receipt.receiptReadingId).toBe('CP-P771')
    expect(receipt.receiptOldRef).toBe('CATH-0003')
    expect(receipt.receiptNo).toBe('RCPT-TO-P241')
    expect(rowCode(adopted)).toBe('CP-P771')
  })

  it('阴极保护确认动作能识别 CP-P771 对应的待确认交接单', () => {
    expect(adoptionTargetForCathodic(cp771, [toP241, otherTurnover])).toBe('TO-P241')
    expect(adoptionTargetForCathodic(cp772Unreviewed, [toP241])).toBe('TO-P241')
    // 样例行不触发采用关联
    expect(adoptionTargetForCathodic(leakedSample, [toP241])).toBeNull()
    // 已确认的交接单不再作为采用目标
    const confirmed = { ...toP241, status: '已确认' }
    expect(adoptionTargetForCathodic(cp771, [confirmed])).toBeNull()
  })

  it('交接地点缺失站别信息时不做站别误杀', () => {
    const vague = turnoverRow({
      id: 303,
      登记编号: 'TO-X1',
      交接地点: '管线现场',
      附注: '引用 CATH-0003',
    })
    const genericOld = cathRow({ id: 201, 登记编号: 'CATH-0003', 附注: '现场 CATH-0003 原记录' })
    const genericCp = cathRow({
      id: 202,
      登记编号: 'CP-P9',
      status: '已复核',
      附注: '补记 CATH-0003，已复核通过',
    })
    const blocked = resolveTurnoverLink(vague, [genericOld, genericCp])
    expect(blocked.kind).toBe('blocked')
    expect(blocked.supplementCode).toBe('CP-P9')
    const adoptedCp = { ...genericCp, adopted: true }
    expect(resolveTurnoverLink(vague, [genericOld, adoptedCp]).kind).toBe('ready')
  })

  it('复核表述变体都能识别，否定式仍算未复核', () => {
    const variants = [
      cathRow({ id: 401, 登记编号: 'CP-V1', status: '待确认', 附注: '东站 P24 补记 CATH-0003，值班员已完成复核' }),
      cathRow({ id: 402, 登记编号: 'CP-V2', status: '草稿', 附注: '补记东站 P24 旧读数 CATH-0003，复核完成' }),
      cathRow({ id: 403, 登记编号: 'CP-V3', status: '待确认', '复核状态': '已复核', 附注: '补 CATH-0003' }),
    ]
    variants.forEach((row) => expect(isReviewedSupplement(row)).toBe(true))
    const negated = cathRow({ id: 404, 登记编号: 'CP-V4', status: '已确认', 附注: '补记 CATH-0003，复核待定' })
    expect(isReviewedSupplement(negated)).toBe(false)
  })
})
