import React, { useId, useState, type CSSProperties, type MouseEvent } from 'react'

export function MailClaimRules() {
  const id = useId()
  const [position, setPosition] = useState<CSSProperties>({ left: 12, top: 12 })
  function positionPanel(event: MouseEvent<HTMLButtonElement>) {
    const rect = event.currentTarget.getBoundingClientRect()
    const width = Math.min(520, innerWidth - 24)
    const left = Math.max(12, Math.min(rect.left, innerWidth - width - 12))
    const below = innerHeight - rect.bottom - 20
    const above = rect.top - 20
    setPosition(below < 240 && above > below
      ? { left, bottom: innerHeight - rect.top + 8, maxHeight: Math.min(innerHeight * .72, above) }
      : { left, top: rect.bottom + 8, maxHeight: Math.min(innerHeight * .72, below) })
  }
  return <>
    <button type="button" className="mail-claim-rules-help" title="查看邮件领取规则" aria-label="查看邮件领取规则"
      popoverTarget={id} onClick={positionPanel}><span aria-hidden="true">?</span></button>
    <div id={id} popover="auto" className="mail-claim-rules-popover" style={position}>
      <div className="mail-claim-rules-doc">
        <h4>自动领取规则</h4>
        <ol>
          <li><strong>法则：</strong>任一附件名称或类别包含“法则”，锁定并禁止自动领取。</li>
          <li><strong>潜修心得：</strong>任一附件名称包含“潜修心得”，允许领取；但仍低于法则保护。</li>
          <li>
            <strong>祈愿价值：</strong>按邮件附件计算是否领取。
            <ul className="mail-protected-resource-list">
              <li>
                炼丹：炼丹灵草匣<span className="mail-protected-resource-value">50</span>、神品灵草匣<span
                  className="mail-protected-resource-value"
                >500</span>、炼丹灵草宝匣<span className="mail-protected-resource-value">100</span>
              </li>
              <li>淬体：淬体精魄<span className="mail-protected-resource-value">10</span></li>
              <li>灵兽：珍品饲灵丸<span className="mail-protected-resource-value">100</span></li>
              <li>洗灵：洗灵奇石<span className="mail-protected-resource-value">10</span></li>
              <li>
                仙花：瑶池玉莲<span className="mail-protected-resource-value">100</span>、造化青莲<span
                  className="mail-protected-resource-value"
                >0</span>
              </li>
            </ul>
            <p className="mail-protected-resource-value-note">
              忽略其他附件，按“数量 × 祈愿价值”分别累计。最大值为 0、最大值不超过 200，或最大价值类型正好是本周祈愿时允许领取；否则留存到对应祈愿周。并列时按仙花 &gt; 洗灵 &gt; 淬体 &gt; 灵兽 &gt; 炼丹确定保留目标。数值并非实际灵石价格。
            </p>
          </li>
          <li><strong>附件未知：</strong>无法解析明确道具名称时留存，不猜测。</li>
          <li><strong>其他附件：</strong>附件名称均已解析且未命中以上规则时，允许单封领取。</li>
        </ol>
        <div className="mail-claim-rules-boundary">
          无附件邮件只参与清理。自动化禁止“一键领取”，仅按邮件 ID 单封领取。标题包含“宗门灵泉活动收益”或“魔狱封阵奖励”的邮件在附件已解析且确认不含法则时，按白名单强制允许领取；法则锁定始终拥有最高优先级。
        </div>
      </div>
    </div>
  </>
}
