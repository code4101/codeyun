import React from 'react'
import { PurchasePlanCard } from './PurchasePlanCard'
import currentRuleImageSrc from './currentRuleImage'
import { currentEventPlans, eventPlans, monthlyPlans, rechargeOptionsText } from './discountPlans'
import originalRuleImageSrc from './originalRuleImage'
import './discount.css'

export default function FanxiuDiscount() {
  return <div className="discount-page">
    <div className="page-shell">
      <header className="page-header">
        <p className="page-kicker">凡修手游</p>
        <h2 className="page-title">凡修优惠券</h2>
        <p className="page-subtitle">可充值档位：{rechargeOptionsText}</p>
      </header>

      <PurchasePlanCard id="discount-monthly" title="每月优惠" plans={monthlyPlans} actionWidth={240} />
      <PurchasePlanCard id="discount-march" title="2026年3月31日活动券" plans={eventPlans} actionWidth={240} />
      <PurchasePlanCard id="discount-may" title="2026年5月29日活动券" plans={currentEventPlans} actionWidth={260} />

      <section className="source-card">
        <h3 className="card-title">原始规则图</h3>
        <div className="card-body source-grid">
          <figure className="source-figure">
            <figcaption>2026年3月31日活动</figcaption>
            <img className="source-image" src={originalRuleImageSrc} alt="凡修2026年3月31日优惠原始规则图" />
          </figure>
          <figure className="source-figure">
            <figcaption>2026年5月29日活动</figcaption>
            <img className="source-image" src={currentRuleImageSrc} alt="凡修2026年5月29日优惠原始规则图" />
          </figure>
        </div>
      </section>
    </div>
  </div>
}
