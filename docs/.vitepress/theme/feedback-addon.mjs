// Stable, public links can preselect an add-on without creating another form.
// Unknown/missing values must never assign reports to a specific add-on.
export function resolveFeedbackAddon(search) {
  const values = new URLSearchParams(search).getAll('addon')
  const key = values.length === 1 ? values[0].trim().toLowerCase() : ''
  switch (key) {
    case 'automat': return 'BAM Automat'
    case 'decal-it':
    case 'decalit': return 'BAM Decal IT'
    default: return 'General BAM Addons'
  }
}
