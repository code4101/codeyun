import {
  FANXIU_CULTIVATION_REALMS,
  FANXIU_CULTIVATION_STAGES,
  parseCultivationText,
  type FanxiuCultivationRealm,
  type FanxiuCultivationStage,
} from '@/features/fanxiu/fanxiuCuijian'

export interface CompanionSetting {
  realm: FanxiuCultivationRealm
  stage: FanxiuCultivationStage
  layer: number | null
}

export interface CuijianSettings {
  hardScore: number | null
  easyScore: number | null
  tolerance: number | null
  companions: CompanionSetting[]
}

export const CUIJIAN_STORAGE_KEY = 'codeyun_fanxiu_cuijian_trial_v1'

const exampleLevels = [
  '大乘后期3层',
  '大乘后期3层',
  '大乘后期2层',
  '大乘后期2层',
  '大乘中期10层',
  '大乘中期10层',
  '大乘前期10层',
  '大乘前期10层',
  '大乘前期1层',
  '大乘前期1层',
]

function createExampleSettings(): CuijianSettings {
  const companions = exampleLevels.map(text => {
    const level = parseCultivationText(text)
    return { realm: level?.realm ?? '大乘', stage: level?.stage ?? '前期', layer: level?.layer ?? 1 }
  })
  return { hardScore: 1112, easyScore: 1055, tolerance: 10, companions }
}

function normalizeScore(value: unknown, fallback: number | null) {
  const normalized = Number(value)
  return Number.isFinite(normalized) ? Math.max(0, Math.trunc(normalized)) : fallback
}

function normalizeCompanion(value: unknown, fallback: CompanionSetting): CompanionSetting {
  const raw = value && typeof value === 'object' ? value as Partial<CompanionSetting> : {}
  const realm = raw.realm && FANXIU_CULTIVATION_REALMS.includes(raw.realm) ? raw.realm : fallback.realm
  const stage = raw.stage && FANXIU_CULTIVATION_STAGES.includes(raw.stage) ? raw.stage : fallback.stage
  const layer = Math.min(10, Math.max(1, Math.trunc(Number(raw.layer) || fallback.layer || 1)))
  return { realm, stage, layer }
}

export function loadCuijianSettings(): CuijianSettings {
  const fallback = createExampleSettings()
  try {
    const raw = window.localStorage.getItem(CUIJIAN_STORAGE_KEY)
    if (!raw) return fallback

    const payload = JSON.parse(raw) as Partial<CuijianSettings>
    const companions = fallback.companions.map((companion, index) =>
      normalizeCompanion(payload.companions?.[index], companion),
    )
    return {
      hardScore: normalizeScore(payload.hardScore, fallback.hardScore),
      easyScore: normalizeScore(payload.easyScore, fallback.easyScore),
      tolerance: normalizeScore(payload.tolerance, fallback.tolerance),
      companions,
    }
  } catch {
    return fallback
  }
}
