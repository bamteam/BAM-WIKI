import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createMarkdownRenderer, disposeMdItInstance } from 'vitepress'

// Use the same Markdown parser and anchor generator as VitePress. The tree
// follows the actual heading hierarchy, including future edits to Features.
export async function buildFeatureSidebars(docsDir) {
  const md = await createMarkdownRenderer(docsDir)
  try {
    return Object.fromEntries(['automat', 'decal-it'].map(addon => {
      const relativePath = `addons/${addon}/features.md`
      const path = resolve(docsDir, relativePath)
      const tokens = md.parse(readFileSync(path, 'utf8'), { path, relativePath, cleanUrls: true })
      const root = []
      const stack = [{ level: 1, items: root }]
      for (let i = 0; i < tokens.length; i++) {
        const token = tokens[i]
        const level = Number(token.tag.slice(1))
        if (token.type !== 'heading_open' || level < 2 || level > 5) continue
        const anchor = token.attrGet('id')
        if (!anchor) throw new Error(`Missing anchor for ${relativePath}: ${tokens[i + 1].content}`)
        const title = tokens[i + 1].children
          .filter(child => child.type === 'text' || child.type === 'code_inline')
          .map(child => child.content).join('').trim()
        const text = title.replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char])
        const node = { text, link: `/addons/${addon}/features#${anchor}` }
        while (stack[stack.length - 1].level >= level) stack.pop()
        const parent = stack[stack.length - 1]
        parent.items.push(node)
        stack.push({ level, get items() { return node.items ??= [] } })
      }
      // Features itself starts closed; deeper branches start open so users see
      // all headings at once and can collapse individual groups when desired.
      const markGroups = items => items.forEach(item => {
        if (item.items?.length) { item.collapsed = false; markGroups(item.items) }
        else delete item.items
      })
      markGroups(root)
      return [addon, root]
    }))
  } finally {
    // Do not reuse this config-time renderer when the real site build creates
    // its own renderer with the project Markdown options.
    disposeMdItInstance()
  }
}
