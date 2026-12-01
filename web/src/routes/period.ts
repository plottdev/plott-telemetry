export const periods = [7, 14, 30, 90] as const;
export type Days = (typeof periods)[number];

export function validateDays(value: unknown): Days {
  return periods.find((days) => days === value) ?? 30;
}
