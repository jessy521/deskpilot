import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { renderMarkdown } from './markdown'

const html = (md: string) => renderToStaticMarkup(<>{renderMarkdown(md)}</>)

describe('renderMarkdown', () => {
  it('renders the kind of reply the agent writes', () => {
    const reply = [
      'This PC is an **ASUS VivoBook 14 (X412DA)** laptop named **VIVOBOOK**.',
      '',
      '**Operating system**',
      '- Windows 11 Home, version 26H2',
      '- Installed on 23 Nov 2026',
      '',
      '**Hardware**',
      '- **Processor:** AMD Ryzen 5 3500U',
    ].join('\n')
    expect(html(reply)).toBe(
      '<p>This PC is an <strong>ASUS VivoBook 14 (X412DA)</strong> laptop named <strong>VIVOBOOK</strong>.</p>' +
        '<p><strong>Operating system</strong></p>' +
        '<ul><li>Windows 11 Home, version 26H2</li><li>Installed on 23 Nov 2026</li></ul>' +
        '<p><strong>Hardware</strong></p>' +
        '<ul><li><strong>Processor:</strong> AMD Ryzen 5 3500U</li></ul>',
    )
  })

  it('shows HTML in a reply as text, never as markup', () => {
    const out = html('<script>alert(1)</script> and <img src=x onerror=alert(1)>')
    expect(out).not.toContain('<script')
    expect(out).not.toContain('<img')
    expect(out).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
  })

  it('does not follow links: they show as their label', () => {
    const out = html('See [the docs](javascript:alert(1)) and [site](https://example.com).')
    expect(out).toBe('<p>See <span class="md-link">the docs</span> and <span class="md-link">site</span>.</p>')
    expect(out).not.toContain('href')
  })

  it('keeps single line breaks inside a paragraph', () => {
    expect(html('first line\nsecond line')).toBe('<p>first line<br/>second line</p>')
  })

  it('renders inline code without formatting inside it', () => {
    expect(html('run `ls **not bold**` now')).toBe('<p>run <code>ls **not bold**</code> now</p>')
  })

  it('renders code blocks, including one still streaming in', () => {
    expect(html('```bash\nls -la\necho <b>\n```')).toBe('<pre><code>ls -la\necho &lt;b&gt;</code></pre>')
    expect(html('```\nhalf a block')).toBe('<pre><code>half a block</code></pre>')
  })

  it('renders numbered lists, nested items and wrapped lines', () => {
    expect(html('1. one\n2. two\n   - sub\n3. three')).toBe(
      '<ol><li>one</li><li>two<ul><li>sub</li></ul></li><li>three</li></ol>',
    )
    expect(html('- an item\n  that wraps')).toBe('<ul><li>an item<br/>that wraps</li></ul>')
  })

  it('renders headings, quotes, rules, italics and strikethrough', () => {
    expect(html('## Done')).toBe('<p class="md-h md-h2">Done</p>')
    expect(html('> careful')).toBe('<blockquote><p>careful</p></blockquote>')
    expect(html('a\n\n---\n\nb')).toBe('<p>a</p><hr/><p>b</p>')
    expect(html('*soft* and _also_ and ~~gone~~')).toBe('<p><em>soft</em> and <em>also</em> and <s>gone</s></p>')
  })

  it('leaves unfinished or ordinary punctuation alone', () => {
    expect(html('**half bold')).toBe('<p>**half bold</p>')
    expect(html('2 * 3 * 4 and snake_case_name')).toBe('<p>2 * 3 * 4 and snake_case_name</p>')
  })
})
