import { request } from './client'

export type ApiResult<T = Record<string, unknown>> = {
  ok: boolean
  message: string
  data: T | null
}

async function post<T = Record<string, unknown>>(path: string, body: unknown): Promise<ApiResult<T>> {
  const response = await request(`/api/meal-release${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return (await response.json()) as ApiResult<T>
}

async function get<T = Record<string, unknown>>(path: string): Promise<ApiResult<T>> {
  const response = await request(`/api/meal-release${path}`)
  return (await response.json()) as ApiResult<T>
}

export const mealReleaseApi = {
  reset: (seconds = 0) => post('/reset', { seconds }),
  snapshot: () => get('/snapshot'),
  reconcile: () => get('/reconcile'),
  advanceClock: (seconds: number) => post('/clock', { seconds }),
  reportAllergy: (table_no: string, seat_no: number, allergen: string) =>
    post('/allergy', { table_no, seat_no, allergen }),
  scan: (code: string) => post('/scan', { code }),
  prepareSealed: (box_id: string, allergens: string[], qty: number) =>
    post('/kitchen/sealed', { box_id, allergens, qty }),
  confirmShared: (table_no: string, dish_id: string, replacement_name: string, allergens: string[]) =>
    post('/kitchen/shared', { table_no, dish_id, replacement_name, allergens }),
  claim: (table_no: string, seat_no: number, voucher_code: string) =>
    post('/claim', { table_no, seat_no, voucher_code }),
  releaseShared: (table_no: string, replacement_id: string) =>
    post('/release-shared', { table_no, replacement_id }),
  receipt: (table_no: string, seat_no: number, dish_ref: string, voucher_code: string) =>
    post('/receipt', { table_no, seat_no, dish_ref, voucher_code }),
  issueVoucher: (table_no: string, seat_no: number, scope: string, ref_id: string) =>
    post('/voucher', { table_no, seat_no, scope, ref_id }),
  mergeWait: (table_no: string, waiting: boolean) => post('/merge-wait', { table_no, waiting }),
}
