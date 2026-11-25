interface PromotionRule {
  qualifyingPayment: number;
  couponValue: number;
  minimumRecharge: number;
  limit: number;
}

interface MonthlyCoupon {
  faceValue: number;
  reduction: number;
  monthlyLimit: number;
}

interface RawPlan {
  actionLabel: string;
  singleActualPayment: number;
  singleFaceValue: number;
  singleRatio: number;
  limit: number;
}

export interface PurchasePlan {
  priority: number;
  actionLabel: string;
  singleActualPayment: number;
  singleFaceValue: number;
  singleRatio: number;
  singlePercentText: string;
  limit: number;
  cumulativeActualPayment: number;
  cumulativeFaceValue: number;
  cumulativeRatio: number;
  cumulativePercentText: string;
}

const rechargeOptions = [6, 30, 68, 98, 128, 198, 328, 488, 648, 998, 1998];

const promotionRules: PromotionRule[] = [
  { qualifyingPayment: 30, couponValue: 28, minimumRecharge: 98, limit: 2 },
  { qualifyingPayment: 98, couponValue: 88, minimumRecharge: 198, limit: 2 },
  { qualifyingPayment: 198, couponValue: 168, minimumRecharge: 328, limit: 2 },
  { qualifyingPayment: 328, couponValue: 248, minimumRecharge: 648, limit: 2 },
  { qualifyingPayment: 648, couponValue: 368, minimumRecharge: 648, limit: 2 },
];
const currentPromotionRules: PromotionRule[] = [
  { qualifyingPayment: 30, couponValue: 25, minimumRecharge: 68, limit: 2 },
  { qualifyingPayment: 68, couponValue: 35, minimumRecharge: 68, limit: 2 },
  { qualifyingPayment: 198, couponValue: 88, minimumRecharge: 128, limit: 2 },
  { qualifyingPayment: 328, couponValue: 138, minimumRecharge: 198, limit: 2 },
  { qualifyingPayment: 648, couponValue: 268, minimumRecharge: 328, limit: 2 },
];

const monthlyCoupons: MonthlyCoupon[] = [
  { faceValue: 68, reduction: 15, monthlyLimit: 4 },
  { faceValue: 328, reduction: 68, monthlyLimit: 3 },
  { faceValue: 30, reduction: 6, monthlyLimit: 2 },
  { faceValue: 648, reduction: 128, monthlyLimit: 3 },
  { faceValue: 128, reduction: 25, monthlyLimit: 2 },
  { faceValue: 198, reduction: 38, monthlyLimit: 4 },
];

const toPercentText = (ratio: number) => `${(ratio * 100).toFixed(2)}%`;

const getBestRechargeFaceValue = (minimumRecharge: number) => {
  const faceValue = rechargeOptions.find((value) => value >= minimumRecharge);
  if (faceValue === undefined) {
    throw new Error(`No recharge option satisfies minimum ${minimumRecharge}`);
  }
  return faceValue;
};

const buildPurchasePlans = (rawPlans: RawPlan[]): PurchasePlan[] => {
  const sortedPlans = [...rawPlans].sort((left, right) => left.singleRatio - right.singleRatio);
  const builtPlans: PurchasePlan[] = [];
  let runningActualPayment = 0;
  let runningFaceValue = 0;

  for (const [index, plan] of sortedPlans.entries()) {
    runningActualPayment += plan.singleActualPayment * plan.limit;
    runningFaceValue += plan.singleFaceValue * plan.limit;

    const cumulativeRatio = runningActualPayment / runningFaceValue;

    builtPlans.push({
      priority: index + 1,
      actionLabel: plan.actionLabel,
      singleActualPayment: plan.singleActualPayment,
      singleFaceValue: plan.singleFaceValue,
      singleRatio: plan.singleRatio,
      singlePercentText: toPercentText(plan.singleRatio),
      limit: plan.limit,
      cumulativeActualPayment: runningActualPayment,
      cumulativeFaceValue: runningFaceValue,
      cumulativeRatio,
      cumulativePercentText: toPercentText(cumulativeRatio),
    });
  }

  return builtPlans;
};

const buildPromotionRawPlans = (rules: PromotionRule[]): RawPlan[] => rules.map((rule) => {
  const couponRechargeFaceValue = getBestRechargeFaceValue(rule.minimumRecharge);
  const couponRechargeActualPayment = couponRechargeFaceValue - rule.couponValue;
  const singleActualPayment = rule.qualifyingPayment + couponRechargeActualPayment;
  const singleFaceValue = rule.qualifyingPayment + couponRechargeFaceValue;
  const singleRatio = singleActualPayment / singleFaceValue;

  return {
    actionLabel: `先充 ${rule.qualifyingPayment} 拿 ${rule.couponValue} 券，再用券充 ${couponRechargeFaceValue}`,
    limit: rule.limit,
    singleActualPayment,
    singleFaceValue,
    singleRatio,
  };
});

const monthlyRawPlans: RawPlan[] = monthlyCoupons.map((coupon) => {
  const singleActualPayment = coupon.faceValue - coupon.reduction;
  const singleFaceValue = coupon.faceValue;
  const singleRatio = singleActualPayment / singleFaceValue;

  return {
    actionLabel: `充 ${coupon.faceValue} 减 ${coupon.reduction}`,
    limit: coupon.monthlyLimit,
    singleActualPayment,
    singleFaceValue,
    singleRatio,
  };
});

export const eventPlans = buildPurchasePlans(buildPromotionRawPlans(promotionRules));
export const currentEventPlans = buildPurchasePlans(buildPromotionRawPlans(currentPromotionRules));
export const monthlyPlans = buildPurchasePlans(monthlyRawPlans);
export const rechargeOptionsText = rechargeOptions.join(' / ');
