import { SEED_ROWS } from './seed'
import type { EntryRow } from './types'

// 本地持久化：数据放在 localStorage 里，刷新、关掉再打开都还在。
//
// 存储约定：
// - 主档仍使用文档约定的 STORAGE_KEY（pipeline-patrol:entries），内容是
//   { 模块key: 行数组 }。合成试验档 / 旧工作区台账都注入在这个键里。
// - 读取已有主档时严格以档内实际键为准：主档里缺少的模块就是空页，
//   绝不能把内置示例 SEED_ROWS 合并进活动数据集，否则保存其他台账时
//   会把示例读数一并写进旧档（阴极保护练习读数串档事故）。
// - 当主档很大（例如夹带 8500 条无关压力归档，约 2MB）时，一次点击只
//   保存被触碰的模块分片（SHARD_PREFIX + 模块key），避免每次动作都同步
//   序列化/写入整个大档，保证点击到首个定时回调的延迟达标。主档保持为
//   导入基线原样保留；读取时用分片覆盖对应模块。
const STORAGE_KEY = 'pipeline-patrol:entries'
const SHARD_PREFIX = 'pipeline-patrol:entries:module:'
// 主档超过该字节数即进入分片写入模式（普通示例档只有几十 KB）。
const LARGE_MONO_BYTES = 256 * 1024

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function hasLocalStorage(): boolean {
  return typeof window !== 'undefined' && !!window.localStorage
}

function shardKey(key: string): string {
  return `${SHARD_PREFIX}${key}`
}

let cache: Record<string, EntryRow[]> | null = null
// 'mono'：整档写回 STORAGE_KEY；'shard'：只写被触碰模块的分片。
let persistMode: 'mono' | 'shard' = 'mono'

function removeAllShards(): void {
  if (!hasLocalStorage()) return
  const keys: string[] = []
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const key = window.localStorage.key(i)
    if (key && key.startsWith(SHARD_PREFIX)) keys.push(key)
  }
  keys.forEach((key) => window.localStorage.removeItem(key))
}

function readShard(key: string): EntryRow[] | null {
  if (!hasLocalStorage()) return null
  const raw = window.localStorage.getItem(shardKey(key))
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as EntryRow[]) : null
  } catch {
    return null
  }
}

function readStorage(): Record<string, EntryRow[]> {
  const fallback = clone(SEED_ROWS)
  if (!hasLocalStorage()) {
    // 单元测试 / 无 DOM 环境：直接使用示例数据的内存副本。
    return fallback
  }

  const raw = window.localStorage.getItem(STORAGE_KEY)
  if (!raw) {
    // 首次打开的空白浏览器：按原体验播种完整示例档并立即落盘。
    removeAllShards()
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(fallback))
    persistMode = 'mono'
    return fallback
  }

  let base: Record<string, EntryRow[]>
  try {
    const parsed = JSON.parse(raw) as Record<string, EntryRow[]>
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('主档格式不正确')
    }
    base = parsed
  } catch {
    // 主档损坏：回到示例数据，避免整页不可用。
    removeAllShards()
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(fallback))
    persistMode = 'mono'
    return fallback
  }

  // 已有的分片（大档模式下历次保存产生）覆盖主档中的对应模块。
  const shardModules: string[] = []
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const key = window.localStorage.key(i)
    if (key && key.startsWith(SHARD_PREFIX)) {
      shardModules.push(key.slice(SHARD_PREFIX.length))
    }
  }

  const effective: Record<string, EntryRow[]> = { ...base }
  shardModules.forEach((moduleKey) => {
    const rows = readShard(moduleKey)
    if (rows) effective[moduleKey] = rows
  })

  persistMode = raw.length > LARGE_MONO_BYTES || shardModules.length > 0 ? 'shard' : 'mono'
  return effective
}

export function allRows(): Record<string, EntryRow[]> {
  if (cache === null) {
    cache = readStorage()
  }
  return cache
}

export function listRows(key: string): EntryRow[] {
  return allRows()[key] ?? []
}

export function saveRows(key: string, rows: EntryRow[]): void {
  const next = { ...allRows(), [key]: rows }
  cache = next
  if (!hasLocalStorage()) {
    return
  }
  if (persistMode === 'shard') {
    // 大档模式：只持久化当前模块，绝不重新序列化 8500 条无关归档。
    window.localStorage.setItem(shardKey(key), JSON.stringify(rows))
    return
  }
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
}

export function resetRows(key: string): EntryRow[] {
  const rows = clone(SEED_ROWS[key] ?? [])
  saveRows(key, rows)
  return rows
}

/**
 * 大档分片模式下，点击时只写了模块分片；页面卸载/隐藏前把合并后的活动档
 * 回写一次主档，保证直接读取 STORAGE_KEY 的旧工具或重开校验也能看到最新状态。
 * 该写入发生在导航阶段，不在点击计时窗口内。
 */
export function flushMonoArchive(): void {
  if (!hasLocalStorage() || cache === null) return
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(cache))
  } catch {
    // 配额或隐私模式下忽略：分片写入本身已经成功，应用内读取不受影响。
  }
}

if (hasLocalStorage() && typeof window.addEventListener === 'function') {
  window.addEventListener('pagehide', flushMonoArchive)
  window.addEventListener('beforeunload', flushMonoArchive)
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') flushMonoArchive()
  })
}

export function storageKey(): string {
  return STORAGE_KEY
}

export function moduleShardKey(key: string): string {
  return shardKey(key)
}
