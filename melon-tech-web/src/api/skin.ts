import { http } from './http'

export type SkinPartItem = {
  name: string
  label: string
  width: number
  height: number
  dataUrl: string
}

export type PartScaleValue = {
  w: number
  h: number
}

export type SkinConvertOptions = {
  name: string
  mode: 'auto' | 'sheet' | 'standing'
  res_mode: 'melon' | 'hd' | 'std' | 'native'
  bg_hint: string
  tolerance: number
  blood_color: string
  width_scale: number
  part_scales?: Record<string, PartScaleValue>
  flip_horizontal: boolean
  pixel_art_nearest: boolean
  crisp_alpha: boolean
  neck_bridge: boolean
  hip_fill: boolean
}

export type SkinConvertResponse = {
  ok: boolean
  filename: string
  size: number
  detectedMode: 'sheet' | 'standing'
  detectedColumns: number
  globalPpu?: number
  melmodBase64: string
  iconPng: string
  previewPng: string
  anatomyPng: string
  parts: SkinPartItem[]
}

export async function convertImageToSkin(
  file: File,
  options: SkinConvertOptions
): Promise<SkinConvertResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('name', options.name)
  form.append('mode', options.mode)
  form.append('res_mode', options.res_mode)
  form.append('bg_hint', options.bg_hint)
  form.append('tolerance', String(options.tolerance))
  form.append('blood_color', options.blood_color)
  form.append('width_scale', String(options.width_scale))
  if (options.part_scales && Object.keys(options.part_scales).length > 0) {
    form.append('part_scales', JSON.stringify(options.part_scales))
  }
  form.append('flip_horizontal', String(options.flip_horizontal))
  form.append('pixel_art_nearest', String(options.pixel_art_nearest))
  form.append('crisp_alpha', String(options.crisp_alpha))
  form.append('neck_bridge', String(options.neck_bridge))
  form.append('hip_fill', String(options.hip_fill))

  const { data } = await http.post('/skin/convert', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 60000,
  })
  return data as SkinConvertResponse
}

export function getSkinTemplateUrl(
  type: 'clean' | 'labeled' = 'clean',
  download = false,
  version: 'v2' | 'v3' = 'v2'
): string {
  const qs = new URLSearchParams({ version, type })
  if (download) qs.set('download', '1')
  return `/api/skin/template?${qs.toString()}`
}
