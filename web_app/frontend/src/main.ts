import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './style.css'

let initialTheme = localStorage.getItem('econexg-theme')
try {
  const cached = localStorage.getItem('econexg-settings')
  if (cached) {
    const parsed = JSON.parse(cached) as { theme?: string }
    if (parsed.theme === 'light' || parsed.theme === 'dark') {
      initialTheme = parsed.theme
    }
  }
} catch {
  // ignore malformed cache
}
document.documentElement.dataset.theme = initialTheme === 'light' ? 'light' : 'dark'

const app = createApp(App)
app.use(createPinia())
app.mount('#app')
