import { defineConfig } from 'vitepress'
import { fileURLToPath } from 'node:url'
import { buildFeatureSidebars } from './feature-sidebar.mjs'

const repo = process.env.GITHUB_REPOSITORY?.split('/')[1]
const isPagesBuild = process.env.GITHUB_ACTIONS === 'true'
const featureSidebars = await buildFeatureSidebars(fileURLToPath(new URL('..', import.meta.url)))

export default defineConfig({
  title: 'BAM Addons',
  description: 'Documentation hub for BAM Blender addons.',
  lang: 'en-US',
  base: isPagesBuild && repo ? `/${repo}/` : '/',
  cleanUrls: true,
  lastUpdated: true,
  themeConfig: {
    logo: '/images/bam-logo.png',
    lastUpdated: {
      text: 'Updated',
      formatOptions: {
        year: 'numeric',
        month: 'long',
        day: 'numeric'
      }
    },
    nav: [
      { text: 'Home', link: '/' },
      { text: 'BAM Decal IT', link: '/addons/decal-it/' },
      { text: 'BAM Automat', link: '/addons/automat/' },
      { text: 'Feedback', link: '/feedback' },
      { text: 'Downloads & source', items: [
        { text: 'Blender Extensions', items: [
          { text: 'BAM AutoMat', link: 'https://extensions.blender.org/add-ons/bam/' },
          { text: 'BAM Decalit', link: 'https://extensions.blender.org/add-ons/bam-decalit/' }
        ] },
        { text: 'GitHub', items: [
          { text: 'AutoMat source', link: 'https://github.com/bamteam/BAM-WIKI/tree/main/addons/automat/BAM' },
          { text: 'Decalit source', link: 'https://github.com/bamteam/BAM-WIKI/tree/main/addons/decalit' },
          { text: 'BAM-WIKI repository', link: 'https://github.com/bamteam/BAM-WIKI' }
        ] },
        { text: 'Release history', items: [
          { text: 'AutoMat releases', link: 'https://github.com/bamteam/BAM-WIKI/releases?q=AutoMat&expanded=true' },
          { text: 'Decalit releases', link: 'https://github.com/bamteam/BAM-WIKI/releases?q=Decalit&expanded=true' }
        ] }
      ] }
    ],
    sidebar: {
      '/addons/decal-it/': [
        {
          text: 'Documentation',
          items: [
            { text: 'Overview', link: '/addons/decal-it/' },
            { text: 'Installation', link: '/addons/decal-it/installation' },
            { text: 'Quick Start', link: '/addons/decal-it/quick-start' },
            { text: 'Features', link: '/addons/decal-it/features', collapsed: true, items: featureSidebars['decal-it'] },
            { text: 'FAQ', link: '/addons/decal-it/faq' },
            { text: 'Changelog', link: '/addons/decal-it/changelog' },
            { text: 'Feedback', link: '/feedback?addon=decal-it' }
          ]
        }
      ],
      '/addons/automat/': [
        {
          text: 'Documentation',
          items: [
            { text: 'Overview', link: '/addons/automat/' },
            { text: 'Installation', link: '/addons/automat/installation' },
            { text: 'Quick Start', link: '/addons/automat/quick-start' },
            { text: 'Features', link: '/addons/automat/features', collapsed: true, items: featureSidebars.automat },
            { text: 'FAQ', link: '/addons/automat/faq' },
            { text: 'Changelog', link: '/addons/automat/changelog' },
            { text: 'Feedback', link: '/feedback?addon=automat' }
          ]
        }
      ],
      '/addons/': [
        {
          text: 'All Addons',
          items: [
            { text: 'Addon Reference', link: '/addons/' },
            { text: 'Installation', link: '/addons/installation' },
            { text: 'Feedback', link: '/feedback' }
          ]
        }
      ]
    },
    search: {
      provider: 'local'
    },
    footer: {
      message: 'BAM Addons documentation.',
      copyright: 'Copyright © 2026 BAM Addons'
    }
  }
})
