import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'

export type Locale = 'zh' | 'en'

const STORAGE_KEY = 'tcipa-locale'
const TITLE_ZH = 'TCIPA 认知持续注意力实验控制台'
const TITLE_EN = 'TCIPA Cognitive Sustained Attention Console'

function readStoredLocale(): Locale {
  if (typeof window === 'undefined') return 'zh'
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    return raw === 'en' ? 'en' : 'zh'
  } catch {
    return 'zh'
  }
}

const locale: Ref<Locale> = ref<Locale>(readStoredLocale())

function syncDocumentMeta(val: Locale): void {
  if (typeof document === 'undefined') return
  document.documentElement.lang = val === 'en' ? 'en' : 'zh-CN'
  document.title = val === 'en' ? TITLE_EN : TITLE_ZH
}

watch(
  locale,
  (val) => {
    syncDocumentMeta(val)
  },
  { immediate: true },
)

let storageBound = false

function bindStorageListener(): void {
  if (storageBound || typeof window === 'undefined') return
  storageBound = true
  window.addEventListener('storage', (evt: StorageEvent) => {
    if (evt.key === STORAGE_KEY) {
      const next: Locale = evt.newValue === 'en' ? 'en' : 'zh'
      if (locale.value !== next) {
        locale.value = next
      }
    }
  })
}

bindStorageListener()

export function setLocale(next: Locale): void {
  locale.value = next
  syncDocumentMeta(next)
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // ignore storage write errors in restricted browsing modes
    }
  }
}

export function toggleLocale(): void {
  setLocale(locale.value === 'zh' ? 'en' : 'zh')
}

export function L(zh: string, en: string): string {
  return locale.value === 'en' ? en : zh
}

export interface I18nApi {
  locale: Ref<Locale>
  isZh: ComputedRef<boolean>
  isEn: ComputedRef<boolean>
  L: (zh: string, en: string) => string
  setLocale: (next: Locale) => void
  toggleLocale: () => void
}

const isZh = computed(() => locale.value === 'zh')
const isEn = computed(() => locale.value === 'en')

export function useI18n(): I18nApi {
  bindStorageListener()
  return {
    locale,
    isZh,
    isEn,
    L,
    setLocale,
    toggleLocale,
  }
}
