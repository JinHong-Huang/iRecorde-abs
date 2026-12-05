import { computed, ref } from 'vue'

export type RouteName = 'start' | 'guard' | 'testing' | 'summary' | 'monitor'

export interface ParsedRoute {
  name: RouteName
  path: string
  search: string
  monitorTab: 'monitor' | 'settings'
}

function cleanPath(raw: string): string {
  const pathOnly = raw.split('?')[0].split('#')[0]
  if (!pathOnly || pathOnly === '/') return '/'
  return pathOnly.replace(/\/+$/, '') || '/'
}

export function parseLocation(pathname: string, search: string): ParsedRoute {
  const p = cleanPath(pathname)
  if (p === '/monitor' || p === '/monitor/settings' || p.startsWith('/monitor/')) {
    const params = new URLSearchParams(search)
    const isSettings = p === '/monitor/settings' || params.get('tab') === 'settings'
    return {
      name: 'monitor',
      path: isSettings ? '/monitor/settings' : '/monitor',
      search,
      monitorTab: isSettings ? 'settings' : 'monitor',
    }
  }
  if (p === '/guard' || p === '/guide') {
    return { name: 'guard', path: '/guard', search: '', monitorTab: 'monitor' }
  }
  if (p === '/testing') {
    return { name: 'testing', path: '/testing', search: '', monitorTab: 'monitor' }
  }
  if (p === '/summary') {
    return { name: 'summary', path: '/summary', search: '', monitorTab: 'monitor' }
  }
  return { name: 'start', path: '/start', search: '', monitorTab: 'monitor' }
}

const currentLocation = ref<ParsedRoute>(
  typeof window !== 'undefined'
    ? parseLocation(window.location.pathname, window.location.search)
    : { name: 'start', path: '/start', search: '', monitorTab: 'monitor' },
)

let listenerBound = false

function syncFromWindow(): void {
  if (typeof window === 'undefined') return
  currentLocation.value = parseLocation(window.location.pathname, window.location.search)
}

function ensureNormalizedUrl(): void {
  if (typeof window === 'undefined') return
  const parsed = parseLocation(window.location.pathname, window.location.search)
  const rawPath = cleanPath(window.location.pathname)
  if (parsed.name === 'monitor') {
    // Normalize /monitor?tab=settings -> /monitor/settings cleanly
    if (parsed.monitorTab === 'settings' && rawPath !== '/monitor/settings') {
      window.history.replaceState({}, '', '/monitor/settings')
    } else if (parsed.monitorTab === 'monitor' && rawPath !== '/monitor') {
      window.history.replaceState({}, '', '/monitor')
    }
  } else if (rawPath !== parsed.path) {
    window.history.replaceState({}, '', parsed.path)
  }
  currentLocation.value = parsed
}

function bindListener(): void {
  if (listenerBound || typeof window === 'undefined') return
  listenerBound = true
  ensureNormalizedUrl()
  window.addEventListener('popstate', syncFromWindow)
}

export function navigateTo(targetPath: string, mode: 'push' | 'replace' = 'push'): void {
  if (typeof window === 'undefined') return
  const [rawPathname, rawSearch = ''] = targetPath.split('?')
  const searchStr = rawSearch ? `?${rawSearch}` : ''
  const parsed = parseLocation(rawPathname, searchStr)
  const nextUrl = parsed.path
  const currentUrl = cleanPath(window.location.pathname)
  if (currentUrl !== nextUrl || window.location.search) {
    if (mode === 'replace') {
      window.history.replaceState({}, '', nextUrl)
    } else {
      window.history.pushState({}, '', nextUrl)
    }
  }
  currentLocation.value = parsed
}

export function useRouter() {
  bindListener()
  return {
    location: currentLocation,
    routeName: computed<RouteName>(() => currentLocation.value.name),
    isMonitorRoute: computed<boolean>(() => currentLocation.value.name === 'monitor'),
    monitorTab: computed<'monitor' | 'settings'>(() => currentLocation.value.monitorTab),
    push: (path: string) => navigateTo(path, 'push'),
    replace: (path: string) => navigateTo(path, 'replace'),
  }
}
