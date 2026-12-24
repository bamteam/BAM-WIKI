import { h } from 'vue'
import { useRoute } from 'vitepress'
import AddonLinks from './components/AddonLinks.vue'
import DefaultTheme from 'vitepress/theme'
import AddonSwitcher from './components/AddonSwitcher.vue'
import BamGallerySlider from './components/BamGallerySlider.vue'
import FeedbackForm from './components/FeedbackForm.vue'
import './custom.css'

export default {
  extends: DefaultTheme,
  Layout() {
    const route = useRoute()
    return h(DefaultTheme.Layout, null, {
      'nav-bar-title-after': () => h(AddonSwitcher),
      'doc-before': () => {
        const match = route.path.match(/\/addons\/(automat|decal-it)\/(.+)$/)
        return match && !/^index(?:\.html)?$/.test(match[2]) ? h(AddonLinks, { addon: match[1] }) : null
      }
    })
  },
  enhanceApp({ app }) {
    app.component('AddonLinks', AddonLinks)
    app.component('BamGallerySlider', BamGallerySlider)
    app.component('FeedbackForm', FeedbackForm)
  }
}
