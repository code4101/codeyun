import React, { useState, type CSSProperties } from 'react'
import { MAX_LIGHTS_DIMENSION, solveLights, type LightPress } from './solveLights'
import './lights.css'

function makeGrid(rows: number, columns: number) {
  return Array.from({ length: rows }, () => new Array<boolean>(columns).fill(false))
}

function Dimension({ name, value, change }: { name: string; value: number; change: (value: number) => void }) {
  return <label className="light-dimension">
    {name}
    <input type="number" min={1} max={MAX_LIGHTS_DIMENSION} step={1} defaultValue={value}
      onChange={event => {
        const next = event.currentTarget.valueAsNumber
        if (Number.isInteger(next) && next >= 1 && next <= MAX_LIGHTS_DIMENSION) change(next)
      }}
      onBlur={event => {
        const input = event.currentTarget
        const raw = input.valueAsNumber
        const next = Number.isFinite(raw) ? Math.max(1, Math.min(MAX_LIGHTS_DIMENSION, Math.round(raw))) : value
        input.value = String(next)
        change(next)
      }}
      onKeyDown={event => {
        if (event.key === 'Enter') {
          event.preventDefault()
          event.currentTarget.blur()
        }
      }} />
  </label>
}

export default function LightsPage() {
  const [grid, setGrid] = useState(() => makeGrid(3, 3))
  const [result, setResult] = useState<LightPress[] | null | undefined>(undefined)
  const rows = grid.length
  const columns = grid[0].length
  const marked = new Set(result?.map(({ row, column }) => row * columns + column))

  function resize(nextRows: number, nextColumns: number) {
    if (nextRows === rows && nextColumns === columns) return
    setGrid(makeGrid(nextRows, nextColumns))
    setResult(undefined)
  }

  function toggle(row: number, column: number) {
    setGrid(previous => previous.map((cells, index) => index === row
      ? cells.map((on, cell) => cell === column ? !on : on) : cells))
    setResult(undefined)
  }

  return <section className="lights-page" aria-labelledby="lights-heading">
    <h1 id="lights-heading">魔法工艺 - 点灯解谜计算器</h1>
    <p className="lights-instructions">按游戏里的状态点亮格子，再计算解法。按标记点击即可点亮全部格子。</p>

    <div className="lights-settings">
      <Dimension name="行数" value={rows} change={value => resize(value, columns)} />
      <Dimension name="列数" value={columns} change={value => resize(rows, value)} />
      <button type="button" onClick={() => { setGrid(makeGrid(rows, columns)); setResult(undefined) }}>重置矩阵</button>
    </div>

    <div className="lights-grid" style={{ '--columns': columns } as CSSProperties} role="group" aria-label="点灯矩阵">
      {grid.flatMap((cells, row) => cells.map((on, column) => {
        const press = marked.has(row * columns + column)
        return <button type="button" key={`${row}:${column}`} className={`light-cell${on ? ' is-on' : ''}${press ? ' is-marked' : ''}`}
          aria-label={`第 ${row + 1} 行第 ${column + 1} 列${press ? '，解法需要点击' : ''}`} aria-pressed={on}
          onClick={() => toggle(row, column)}>
          {press && <span aria-hidden="true">点击</span>}
        </button>
      }))}
    </div>

    <button type="button" className="lights-solve" onClick={() => setResult(solveLights(grid))}>计算最优解法</button>
    {result !== undefined && <p role="status" className="lights-result">
      {result === null ? '当前状态无解，请检查输入。' : `需要点击 ${result.length} 次`}
    </p>}
  </section>
}
