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
      'sidebar-nav-before': () => h(AddonSwitcher),
      'doc-before': () => {
        const match = route.path.match(/\/addons\/(automat|decal-it)\/(.+)$/)
        return match && !/^index(?:\.html)?$/.test(match[2]) ? h(AddonLinks, { addon: match[1] }) : null
      }
    })
  },
  enhanceApp({ app, router }) {
    // The VitePress route path excludes its query string. Notify the form even
    // on same-page query changes, such as switching from one report link to another.
    if (typeof window !== 'undefined') {
      const previous = router.onAfterRouteChange ?? router.onAfterRouteChanged
      router.onAfterRouteChange = async (href) => {
        await previous?.(href)
        window.dispatchEvent(new Event('bam:routechange'))
      }
    }
    app.component('AddonLinks', AddonLinks)
    app.component('BamGallerySlider', BamGallerySlider)
    app.component('FeedbackForm', FeedbackForm)
  }
}
