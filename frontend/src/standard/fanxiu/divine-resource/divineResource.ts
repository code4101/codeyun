export const DAILY_OUTPUT_STONE_VALUE = 57.6

const resources = {
  天雷竹: { activity: '魔道入侵', unitStoneValue: 0.6 },
  玄玉葫芦: { activity: '云梦试剑', unitStoneValue: 0.4 },
  星海火树: { activity: '兽渊探秘', unitStoneValue: 0.3 },
  堕天松: { activity: '虚天殿', unitStoneValue: 0.2 },
  灵眼神树: { activity: '天地弈局', unitStoneValue: 0.15 },
} as const

type ResourceName = keyof typeof resources

export const divineResources = Object.entries(resources).map(([name, resource]) => {
  const dailyOutputCount = Math.round(DAILY_OUTPUT_STONE_VALUE / resource.unitStoneValue)
  return {
    name,
    ...resource,
    dailyOutputCount,
    weeklyOutputCount: dailyOutputCount * 7,
  }
})

function valueOptions<Row extends { totalStoneValue: number }>(options: readonly [Row, ...Row[]]) {
  const values = options.map(option => option.totalStoneValue)
  const min = Math.min(...values)
  const max = Math.max(...values)
  return {
    min,
    max,
    rows: options.map(option => ({
      ...option,
      relativeValuePercent: Math.round(option.totalStoneValue / min * 100),
    })),
  }
}

function chestOption(name: ResourceName, optionCount: number) {
  const { unitStoneValue } = resources[name]
  return { name, optionCount, unitStoneValue, totalStoneValue: optionCount * unitStoneValue }
}

export const divineChestOptions = valueOptions([
  chestOption('天雷竹', 6700),
  chestOption('堕天松', 20000),
  chestOption('星海火树', 13300),
  chestOption('玄玉葫芦', 10000),
  chestOption('灵眼神树', 26700),
])

function baiyeOption(optionName: string, name: ResourceName, count: number) {
  return {
    optionName,
    rewardSummary: `${name} ${count}`,
    totalStoneValue: count * resources[name].unitStoneValue,
  }
}

export const baiyeOptions = valueOptions([
  {
    optionName: '巅峰',
    rewardSummary: '淬体精魄20 + 珍品饲灵丸20 + 炼丹灵草匣',
    totalStoneValue: 600,
  },
  baiyeOption('魔道', '天雷竹', 1100),
  baiyeOption('万剑', '玄玉葫芦', 1500),
  baiyeOption('潮汐', '星海火树', 2000),
  baiyeOption('幻虚', '堕天松', 3000),
  baiyeOption('仙弈', '灵眼神树', 4000),
])
