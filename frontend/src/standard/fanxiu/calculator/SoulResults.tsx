import React from 'react'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { colors } from './soulLayout'
import type { SoulSolution } from './solveSoulLayout'

const scoreLevels = [
  ['一级', 1, 0, 0, 0], ['二级', 2, 1, 2_300, 72_000], ['三级', 3, 2, 12_900, 403_000],
  ['四级', 4, 3, 30_900, 1_944_000], ['神品', 4, 4, 74_400, 2_844_000],
  ['神品一星', 4, 4, 92_800, 5_688_000], ['神品二星', 4, 4, 125_200, 5_688_000],
  ['神品三星', 4, 4, 157_200, 8_532_000], ['神品四星', 4, 4, 189_200, 8_532_000],
  ['神品五星', 4, 4, 221_400, 8_532_000],
] as const

export function SoulResults({ solution, calculating }: { solution: SoulSolution | null; calculating: boolean }) {
  return <section className="soul-results" aria-label="计算结果">
    <h2>计算结果</h2>
    {calculating ? <p role="status">正在计算最优解…</p>
      : solution ? <>
        <p role="status">最高得分 <strong>{formatChineseCompactNumber(solution.score)}</strong></p>
        <CatalogViewport label="兽魂背包">
          <div className="soul-board" style={{ gridTemplateColumns: `repeat(${solution.cols}, 40px)` }}>
            {solution.grid.map((id, index) => <span key={index} data-item={id || undefined}
              style={id ? { backgroundColor: colors[(id - 1) % colors.length] } : undefined}>{id || ''}</span>)}
          </div>
        </CatalogViewport>
      </> : <p>点击“计算最优解”查看结果</p>}
  </section>
}

export function SoulScoreGuide() {
  return <section className="soul-score-guide">
    <h2>单件兽魂评分</h2>
    <CatalogViewport label="评分表">
      <table aria-label="单件兽魂评分">
        <thead><tr>{['品级', '格数', '计分词条', '最低分', '最高分'].map(heading => <th key={heading} scope="col">{heading}</th>)}</tr></thead>
        <tbody>{scoreLevels.map(([level, cells, entries, min, max]) => <tr key={level}>
          <th scope="row">{level}</th><td>{cells}</td><td>{entries}</td>
          <td>{formatChineseCompactNumber(min)}</td><td>{formatChineseCompactNumber(max)}</td>
        </tr>)}</tbody>
      </table>
    </CatalogViewport>
  </section>
}
