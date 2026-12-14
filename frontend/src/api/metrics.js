export const INCOME_CATS = ["MarketRent", "LTL", "Vacancy", "Concessions", "BadDebt", "RUBSInc", "RetailInc", "OtherInc"];
export const OPEX_CATS = ["Payroll", "MgmtFee", "Landscaping", "Repairs", "Turnover", "Utilities", "SecurityLife", "Advert", "Admin"];
export const OTHER_CATS = ["Insurance", "PropTax", "MiscExp", "CapEx"];
export function summarize(items) {
  const cents = {};
  let unclassified = 0;
  for (const row of items) {
    const key = row.final_category;
    if (!key) {
      unclassified++;
      continue;
    }
    cents[key] = (cents[key] || 0) + Math.round(row.trailing_total * 100);
  }
  const sum = (cats) => cats.reduce((total, cat) => total + (cents[cat] || 0), 0);
  const income = sum(INCOME_CATS);
  const opex = sum(OPEX_CATS);
  const other = sum(OTHER_CATS);
  return {
    totals: Object.fromEntries(Object.entries(cents).map(([key, value]) => [key, value / 100])),
    totalIncome: income / 100,
    totalOpex: opex / 100,
    noi: (income - opex) / 100,
    noiAfterAll: (income - opex - other) / 100,
    unclassified
  };
}
