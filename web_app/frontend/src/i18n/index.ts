import { computed, ref } from 'vue'

export type Locale = 'zh' | 'en'

const STORAGE_KEY = 'econexg-locale'

function detectInitialLocale(): Locale {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved === 'en' || saved === 'zh') return saved
  } catch {
    // ignore storage errors
  }
  if (typeof navigator !== 'undefined') {
    const lang = (navigator.language || '').toLowerCase()
    if (lang.startsWith('en')) return 'en'
  }
  return 'zh'
}

const currentLocale = ref<Locale>(detectInitialLocale())

function applyDocumentMeta(loc: Locale): void {
  if (typeof document === 'undefined') return
  document.documentElement.lang = loc === 'en' ? 'en' : 'zh-CN'
  document.title = loc === 'en' ? 'eConEXG Web Console' : 'eConEXG 脑电/肌电 Web 控制台'
}

applyDocumentMeta(currentLocale.value)

export function setGlobalLocale(loc: Locale): void {
  currentLocale.value = loc
  applyDocumentMeta(loc)
  try {
    localStorage.setItem(STORAGE_KEY, loc)
  } catch {
    // ignore storage errors
  }
}

export function getLocale(): Locale {
  return currentLocale.value
}

export function L(zh: string, en: string): string {
  return currentLocale.value === 'en' ? en : zh
}

export function useI18n() {
  const isZh = computed(() => currentLocale.value === 'zh')
  const isEn = computed(() => currentLocale.value === 'en')

  return {
    locale: currentLocale,
    isZh,
    isEn,
    L,
    setLocale: setGlobalLocale,
  }
}
