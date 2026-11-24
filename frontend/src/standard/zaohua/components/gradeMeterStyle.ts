const tierColors = ['#7f878c', '#2f8798', '#7449a8', '#b56b24', '#a62f46']

export function gradeMeterStyle(rawRank = 0, textColor = '#2f3437') {
  const rank = Math.max(1, Math.min(15, Math.trunc(rawRank || 1)))
  const quality = ((rank - 1) % 3) + 1
  return {
    '--grade-tier-color': tierColors[Math.ceil(rank / 3) - 1],
    '--grade-fill-width': `${quality * 100 / 3}%`,
    '--grade-meter-text': textColor,
  }
}
