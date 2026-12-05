export type MontageSystem = '10-20' | '10-10' | '10-5'
export type BrainLobe = 'frontal' | 'central' | 'parietal' | 'temporal' | 'occipital'
export type Hemisphere = 'L' | 'M' | 'R'

export interface ElectrodeCoord {
  name: string
  x: number // -100..+100 (left to right), >100 = sub-equatorial/mastoid
  y: number // -100..+100 (nasion top to inion bottom)
  system: MontageSystem
  lobe: BrainLobe
  hemi: Hemisphere
}

const HEAD_RADIUS = 100

/**
 * Convert spherical polar coordinates on the 10-20/10-10 cap into
 * Azimuthal Equidistant Projection (top-down, nose up, left=left).
 * radiusNorm: 0.0 = Cz, 1.0 = equator (Fpz-T7-Oz-T8), 1.12 = sub-equatorial (TP9/TP10/Iz)
 * azimuthDeg: 0 = Nasion (top), +90 = Right ear (T8), 180 = Inion (bottom), -90 = Left ear (T7)
 */
function polarToXY(radiusNorm: number, azimuthDeg: number): { x: number; y: number } {
  const rad = (azimuthDeg * Math.PI) / 180
  const r = radiusNorm * HEAD_RADIUS
  return {
    x: Number((r * Math.sin(rad)).toFixed(2)),
    y: Number((-r * Math.cos(rad)).toFixed(2)),
  }
}

function el(
  name: string,
  radiusNorm: number,
  azimuthDeg: number,
  system: MontageSystem,
  lobe: BrainLobe,
  hemi: Hemisphere,
): ElectrodeCoord {
  const { x, y } = polarToXY(radiusNorm, azimuthDeg)
  return { name, x, y, system, lobe, hemi }
}

function xy(
  name: string,
  xNorm: number,
  yNorm: number,
  system: MontageSystem,
  lobe: BrainLobe,
  hemi: Hemisphere,
): ElectrodeCoord {
  return {
    name,
    x: Number((xNorm * HEAD_RADIUS).toFixed(2)),
    y: Number((yNorm * HEAD_RADIUS).toFixed(2)),
    system,
    lobe,
    hemi,
  }
}

export const STANDARD_ELECTRODES: ElectrodeCoord[] = [
  // --- Sagittal Midline (10-20 & 10-10) ---
  el('Fpz', 1.0, 0, '10-20', 'frontal', 'M'),
  el('AFz', 0.76, 0, '10-10', 'frontal', 'M'),
  el('Fz', 0.5, 0, '10-20', 'frontal', 'M'),
  el('FCz', 0.25, 0, '10-10', 'central', 'M'),
  el('Cz', 0.0, 0, '10-20', 'central', 'M'),
  el('CPz', 0.25, 180, '10-10', 'parietal', 'M'),
  el('Pz', 0.5, 180, '10-20', 'parietal', 'M'),
  el('POz', 0.76, 180, '10-10', 'occipital', 'M'),
  el('Oz', 1.0, 180, '10-20', 'occipital', 'M'),
  el('Iz', 1.13, 180, '10-10', 'occipital', 'M'),

  // --- Outer Circumference (10-20 / 10-10 Equator, every 18 deg) ---
  el('Fp1', 1.0, -18, '10-20', 'frontal', 'L'),
  el('Fp2', 1.0, 18, '10-20', 'frontal', 'R'),
  el('AF7', 1.0, -36, '10-10', 'frontal', 'L'),
  el('AF8', 1.0, 36, '10-10', 'frontal', 'R'),
  el('F7', 1.0, -54, '10-20', 'frontal', 'L'),
  el('F8', 1.0, 54, '10-20', 'frontal', 'R'),
  el('FT7', 1.0, -72, '10-10', 'temporal', 'L'),
  el('FT8', 1.0, 72, '10-10', 'temporal', 'R'),
  el('T7', 1.0, -90, '10-20', 'temporal', 'L'),
  el('T8', 1.0, 90, '10-20', 'temporal', 'R'),
  el('TP7', 1.0, -108, '10-10', 'temporal', 'L'),
  el('TP8', 1.0, 108, '10-10', 'temporal', 'R'),
  el('P7', 1.0, -126, '10-20', 'parietal', 'L'),
  el('P8', 1.0, 126, '10-20', 'parietal', 'R'),
  el('PO7', 1.0, -144, '10-10', 'occipital', 'L'),
  el('PO8', 1.0, 144, '10-10', 'occipital', 'R'),
  el('O1', 1.0, -162, '10-20', 'occipital', 'L'),
  el('O2', 1.0, 162, '10-20', 'occipital', 'R'),

  // --- Sub-equatorial / Ear / Mastoid (10-10) ---
  el('F9', 1.13, -54, '10-10', 'frontal', 'L'),
  el('F10', 1.13, 54, '10-10', 'frontal', 'R'),
  el('FT9', 1.13, -72, '10-10', 'temporal', 'L'),
  el('FT10', 1.13, 72, '10-10', 'temporal', 'R'),
  el('T9', 1.13, -90, '10-10', 'temporal', 'L'),
  el('T10', 1.13, 90, '10-10', 'temporal', 'R'),
  el('TP9', 1.13, -108, '10-10', 'temporal', 'L'),
  el('TP10', 1.13, 108, '10-10', 'temporal', 'R'),
  el('P9', 1.13, -126, '10-10', 'parietal', 'L'),
  el('P10', 1.13, 126, '10-10', 'parietal', 'R'),

  // --- AF row (10-10) ---
  xy('AF3', -0.34, -0.74, '10-10', 'frontal', 'L'),
  xy('AF4', 0.34, -0.74, '10-10', 'frontal', 'R'),

  // --- F row (10-20 + 10-10) ---
  xy('F5', -0.62, -0.53, '10-10', 'frontal', 'L'),
  xy('F3', -0.43, -0.51, '10-20', 'frontal', 'L'),
  xy('F1', -0.22, -0.50, '10-10', 'frontal', 'L'),
  xy('F2', 0.22, -0.50, '10-10', 'frontal', 'R'),
  xy('F4', 0.43, -0.51, '10-20', 'frontal', 'R'),
  xy('F6', 0.62, -0.53, '10-10', 'frontal', 'R'),

  // --- FC row (10-10) ---
  xy('FC5', -0.71, -0.27, '10-10', 'central', 'L'),
  xy('FC3', -0.49, -0.26, '10-10', 'central', 'L'),
  xy('FC1', -0.25, -0.25, '10-10', 'central', 'L'),
  xy('FC2', 0.25, -0.25, '10-10', 'central', 'R'),
  xy('FC4', 0.49, -0.26, '10-10', 'central', 'R'),
  xy('FC6', 0.71, -0.27, '10-10', 'central', 'R'),

  // --- C coronal row (10-20 + 10-10) ---
  xy('C5', -0.75, 0.0, '10-10', 'central', 'L'),
  xy('C3', -0.5, 0.0, '10-20', 'central', 'L'),
  xy('C1', -0.25, 0.0, '10-10', 'central', 'L'),
  xy('C2', 0.25, 0.0, '10-10', 'central', 'R'),
  xy('C4', 0.5, 0.0, '10-20', 'central', 'R'),
  xy('C6', 0.75, 0.0, '10-10', 'central', 'R'),

  // --- CP row (10-10) ---
  xy('CP5', -0.71, 0.27, '10-10', 'parietal', 'L'),
  xy('CP3', -0.49, 0.26, '10-10', 'parietal', 'L'),
  xy('CP1', -0.25, 0.25, '10-10', 'parietal', 'L'),
  xy('CP2', 0.25, 0.25, '10-10', 'parietal', 'R'),
  xy('CP4', 0.49, 0.26, '10-10', 'parietal', 'R'),
  xy('CP6', 0.71, 0.27, '10-10', 'parietal', 'R'),

  // --- P row (10-20 + 10-10) ---
  xy('P5', -0.62, 0.53, '10-10', 'parietal', 'L'),
  xy('P3', -0.43, 0.51, '10-20', 'parietal', 'L'),
  xy('P1', -0.22, 0.50, '10-10', 'parietal', 'L'),
  xy('P2', 0.22, 0.50, '10-10', 'parietal', 'R'),
  xy('P4', 0.43, 0.51, '10-20', 'parietal', 'R'),
  xy('P6', 0.62, 0.53, '10-10', 'parietal', 'R'),

  // --- PO row (10-10) ---
  xy('PO3', -0.34, 0.74, '10-10', 'occipital', 'L'),
  xy('PO4', 0.34, 0.74, '10-10', 'occipital', 'R'),

  // --- 10-5 High-Density Intermediate Grid ---
  xy('AFp1', -0.17, -0.88, '10-5', 'frontal', 'L'),
  xy('AFp2', 0.17, -0.88, '10-5', 'frontal', 'R'),
  xy('AFF5h', -0.52, -0.66, '10-5', 'frontal', 'L'),
  xy('AFF1h', -0.18, -0.63, '10-5', 'frontal', 'L'),
  xy('AFF2h', 0.18, -0.63, '10-5', 'frontal', 'R'),
  xy('AFF6h', 0.52, -0.66, '10-5', 'frontal', 'R'),
  xy('FFT7h', -0.84, -0.42, '10-5', 'temporal', 'L'),
  xy('FFC5h', -0.66, -0.40, '10-5', 'frontal', 'L'),
  xy('FFC3h', -0.46, -0.38, '10-5', 'frontal', 'L'),
  xy('FFC1h', -0.19, -0.37, '10-5', 'frontal', 'L'),
  xy('FFC2h', 0.19, -0.37, '10-5', 'frontal', 'R'),
  xy('FFC4h', 0.46, -0.38, '10-5', 'frontal', 'R'),
  xy('FFC6h', 0.66, -0.40, '10-5', 'frontal', 'R'),
  xy('FFT8h', 0.84, -0.42, '10-5', 'temporal', 'R'),
  xy('FTT7h', -0.87, -0.14, '10-5', 'temporal', 'L'),
  xy('FCC5h', -0.73, -0.13, '10-5', 'central', 'L'),
  xy('FCC3h', -0.50, -0.13, '10-5', 'central', 'L'),
  xy('FCC1h', -0.25, -0.13, '10-5', 'central', 'L'),
  xy('FCC2h', 0.25, -0.13, '10-5', 'central', 'R'),
  xy('FCC4h', 0.50, -0.13, '10-5', 'central', 'R'),
  xy('FCC6h', 0.73, -0.13, '10-5', 'central', 'R'),
  xy('FTT8h', 0.87, -0.14, '10-5', 'temporal', 'R'),
  xy('TTP7h', -0.87, 0.14, '10-5', 'temporal', 'L'),
  xy('CCP5h', -0.73, 0.13, '10-5', 'central', 'L'),
  xy('CCP3h', -0.50, 0.13, '10-5', 'central', 'L'),
  xy('CCP1h', -0.25, 0.13, '10-5', 'central', 'L'),
  xy('CCP2h', 0.25, 0.13, '10-5', 'central', 'R'),
  xy('CCP4h', 0.50, 0.13, '10-5', 'central', 'R'),
  xy('CCP6h', 0.73, 0.13, '10-5', 'central', 'R'),
  xy('TTP8h', 0.87, 0.14, '10-5', 'temporal', 'R'),
  xy('TPP7h', -0.84, 0.42, '10-5', 'temporal', 'L'),
  xy('CPP5h', -0.66, 0.40, '10-5', 'parietal', 'L'),
  xy('CPP3h', -0.46, 0.38, '10-5', 'parietal', 'L'),
  xy('CPP1h', -0.19, 0.37, '10-5', 'parietal', 'L'),
  xy('CPP2h', 0.19, 0.37, '10-5', 'parietal', 'R'),
  xy('CPP4h', 0.46, 0.38, '10-5', 'parietal', 'R'),
  xy('CPP6h', 0.66, 0.40, '10-5', 'parietal', 'R'),
  xy('TPP8h', 0.84, 0.42, '10-5', 'temporal', 'R'),
  xy('PPO5h', -0.52, 0.66, '10-5', 'parietal', 'L'),
  xy('PPO1h', -0.18, 0.63, '10-5', 'parietal', 'L'),
  xy('PPO2h', 0.18, 0.63, '10-5', 'parietal', 'R'),
  xy('PPO6h', 0.52, 0.66, '10-5', 'parietal', 'R'),
  xy('POO1', -0.17, 0.88, '10-5', 'occipital', 'L'),
  xy('POO2', 0.17, 0.88, '10-5', 'occipital', 'R'),
]

const ALIAS_MAP: Record<string, string> = {
  T3: 'T7',
  T4: 'T8',
  T5: 'P7',
  T6: 'P8',
  M1: 'TP9',
  M2: 'TP10',
  A1: 'T9',
  A2: 'T10',
}

const BY_UPPER = new Map<string, ElectrodeCoord>()
for (const item of STANDARD_ELECTRODES) {
  BY_UPPER.set(item.name.toUpperCase(), item)
}

export function normalizeElectrodeName(raw: string): string {
  const upper = raw.trim().toUpperCase()
  const aliased = ALIAS_MAP[upper] ?? upper
  return BY_UPPER.get(aliased)?.name ?? raw.trim()
}

export function findElectrodeCoord(label: string): ElectrodeCoord | null {
  const upper = label.trim().toUpperCase()
  const aliased = ALIAS_MAP[upper] ?? upper
  return BY_UPPER.get(aliased) ?? null
}

export function getElectrodesBySystem(system: MontageSystem): ElectrodeCoord[] {
  if (system === '10-20') {
    return STANDARD_ELECTRODES.filter((item) => item.system === '10-20')
  }
  if (system === '10-10') {
    return STANDARD_ELECTRODES.filter(
      (item) => item.system === '10-20' || item.system === '10-10',
    )
  }
  return STANDARD_ELECTRODES
}

export const LOBE_LABELS: Record<BrainLobe, string> = {
  frontal: '额叶 Frontal',
  central: '中央区 Central',
  parietal: '顶叶 Parietal',
  temporal: '颞叶 Temporal',
  occipital: '枕叶 Occipital',
}

export const LOBE_LABELS_EN: Record<BrainLobe, string> = {
  frontal: 'Frontal',
  central: 'Central',
  parietal: 'Parietal',
  temporal: 'Temporal',
  occipital: 'Occipital',
}
