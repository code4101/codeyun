import React, { useId, useRef } from 'react'
import type { FanxiuExchangeActivityDetail, FanxiuExchangeShopItem } from '@/api/fanxiu/activities'
import { formatChineseCompactNumber as formatNumber } from '@/utils/numberFormat'
import { formatActivityUpdatedAt } from '../components/activityStatus'

function plannedShopGroups({ shop_items: items, exchange_plan: plan }: FanxiuExchangeActivityDetail) {
  const byGoodsId = new Map(items.map(item => [item.goods_id, item]))
  const priorityIds = plan?.priority_order_ids ?? []
  const included = new Set<number>()
  const groups = priorityIds.map((id, index) => {
    const products = (plan?.priority_group_goods_ids?.[id] ?? [])
      .map(goodsId => byGoodsId.get(goodsId))
      .filter((item): item is FanxiuExchangeShopItem => Boolean(item && !included.has(item.goods_id)))
    products.forEach(item => included.add(item.goods_id))
    return { id, level: index + 1, products }
  })
  // Older snapshots can contain items without a semantic priority group.
  const ungrouped = items.filter(item => !included.has(item.goods_id))
  const id = '不需要领'
  const index = priorityIds.indexOf(id)
  groups.push({ id, level: index < 0 ? priorityIds.length + 1 : index + 1, products: ungrouped })
  return groups
}

function ExchangeRules() {
  const id = useId()
  const rules = useRef<HTMLDivElement>(null)
  return <div className="exchange-title">
    <h3>兑换宝阁</h3>
    <button type="button" className="exchange-help" aria-label="查看兑换规则" popoverTarget={id}
      onClick={event => {
        const popup = rules.current
        if (!popup) return
        const anchor = event.currentTarget.getBoundingClientRect()
        const width = Math.min(440, window.innerWidth - 24)
        popup.style.left = `${Math.max(12, Math.min(anchor.left, window.innerWidth - 12 - width))}px`
        popup.style.top = `${anchor.bottom + 8}px`
        popup.style.maxHeight = `max(100px, calc(100dvh - ${anchor.bottom + 20}px))`
      }}><span aria-hidden="true">?</span></button>
    <div id={id} ref={rules} popover="auto" className="exchange-rules" role="region" aria-label="兑换规则">
      <h4>兑换规则</h4>
      <ul>
        <li><strong>等级与 ID：</strong>按后端固定规则展示业务档次；每档只展开本期兑换宝阁实际存在的商品。</li>
        <li><strong>优先级：</strong>等级就是后端算法给出的固定领取顺序，前端只读展示。</li>
        <li><strong>锁定：</strong>“锁定”表示按优先级预留兑币但暂不领取，前端只读展示。</li>
        <li><strong>跨周预留：</strong>由后端根据活动页面关闭时间与祈愿周边界自动计算。</li>
        <li><strong>活动目标：</strong>后端按活动规则计算目标档次；不限量玄灵丹只作兑币溢出兜底。</li>
        <li><strong>累计兑币：</strong>累计实际领取和锁定预留；不限购商品不计算总计及累计。</li>
        <li><strong>还需挑战：</strong>按近期挑战速度估算达到该行累计兑币还需挑战多少次；速度尚无数据、已经满足或不限购时留空。</li>
      </ul>
    </div>
  </div>
}

export function ExchangeShop({ activity }: { activity: FanxiuExchangeActivityDetail }) {
  const groups = plannedShopGroups(activity)
  const updatedAt = activity.currency_captured_at || activity.captured_at
  const currency = activity.currency_name || '代币'
  return <section className="exchange-shop">
    <header className="exchange-shop-heading">
      <ExchangeRules />
      <div className="exchange-muted">
        {activity.currency_fact_fresh ? '当前兑币' : '最近兑币'} {formatNumber(activity.current_currency)}，活动累计 {formatNumber(activity.cumulative_currency)}（{activity.currency_name}）
        {updatedAt && ` ，最后更新 ${formatActivityUpdatedAt(updatedAt)}`}
        {!activity.budget_ready && <>， <span className="exchange-budget" title={activity.budget_block_reason}>预算未就绪</span></>}
      </div>
      <div className="exchange-muted">
        本期兑换宝阁 {activity.shop_items.length} 项，清单采集 {activity.shop_snapshot_captured_at
          ? formatActivityUpdatedAt(activity.shop_snapshot_captured_at) : '时间未知'}。
        {activity.shop_refresh_status === 'retained' && ` 商品清单已保留；本次购买进度未刷新：${activity.shop_refresh_reason || '运行态页面未加载'}`}
        {activity.shop_refresh_status === 'updated' && ' 商品与购买进度已刷新。'}
      </div>
    </header>
    <div className="schedule-ranking-scroll">
      <table aria-label="兑换宝阁">
        <thead><tr>
          <th>等级</th><th>ID</th><th>锁定</th><th>名称</th>
          <th className="number-cell">所需{currency}</th><th className="number-cell">限购数量</th>
          <th className="number-cell">已购</th><th className="number-cell">剩余</th>
          <th className="number-cell">总计{currency}</th><th className="number-cell">累计{currency}</th>
          <th className="number-cell">还需挑战</th>
        </tr></thead>
        <tbody>
          {!activity.shop_items.length && <tr><td className="empty-cell" colSpan={11}>暂无兑换数据</td></tr>}
          {groups.flatMap(({ id, level, products }) => products.map((item, index) => <tr key={item.id}>
            {index === 0 && <>
              <td className="exchange-priority" rowSpan={products.length}>{level}</td>
              <td className="exchange-priority" rowSpan={products.length}>{id}</td>
            </>}
            <td>{item.locked ? '锁定' : '—'}</td>
            <td>{item.name} {item.goods_num > 1 && <span className="exchange-muted">×{item.goods_num}</span>}</td>
            <td className="number-cell exchange-price"><span>
              {item.original_price != null && item.original_price > item.token_cost && <del>{formatNumber(item.original_price)}</del>}
              {formatNumber(item.token_cost)}
            </span></td>
            <td className="number-cell">{item.purchase_limit < 0 ? '不限' : formatNumber(item.purchase_limit)}</td>
            <td className="number-cell">{formatNumber(item.purchased_count)}</td>
            <td className="number-cell">{item.purchase_limit < 0 ? '不限' : formatNumber(Math.max(0, item.purchase_limit - item.purchased_count))}</td>
            <td className="number-cell">{item.row_total_tokens == null ? '—' : formatNumber(item.row_total_tokens)}</td>
            <td className="number-cell exchange-cumulative">{item.cumulative_tokens == null ? '—' : formatNumber(item.cumulative_tokens)}</td>
            <td className="number-cell">{item.remaining_challenges == null ? '' : formatNumber(item.remaining_challenges)}</td>
          </tr>))}
        </tbody>
      </table>
    </div>
  </section>
}
