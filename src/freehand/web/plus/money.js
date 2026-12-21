export const cnyMoney = (n) => {
  if (!n) return "¥0.00";
  if (n > 0 && n < 0.01) return "<¥0.01";
  return "¥" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};
