import { Fragment, type ReactNode } from 'react'

/**
 * Markdown for the agent's replies, rendered as React elements (never as HTML, so anything a reply
 * contains, `<script>` included, shows as text). Like the phone app, links are not followed: text
 * from the computer is untrusted, so a link shows as its label.
 *
 * Blocks: paragraphs (single newlines kept as line breaks), # headings, - * + bullet lists and
 * 1. numbered lists (one level of nesting), > quotes, ``` code blocks, and --- rules.
 * Inline: **bold** __bold__ *italic* _italic_ ~~strike~~ `code` [label](url).
 * Anything unfinished (say, mid-stream) is left as it was typed.
 */
export function renderMarkdown(text: string): ReactNode {
  return blocks(text.replace(/\r\n?/g, '\n'))
}

type ListItem = { text: string; children: ListItem[] }

const BULLET = /^(\s*)([-*+])\s+(.*)$/
const NUMBERED = /^(\s*)(\d+)[.)]\s+(.*)$/
const HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/
const FENCE = /^\s*(```|~~~)/
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/
const QUOTE = /^\s*>\s?(.*)$/

function blocks(src: string): ReactNode[] {
  const lines = src.split('\n')
  const out: ReactNode[] = []
  let i = 0
  let key = 0

  while (i < lines.length) {
    const line = lines[i]

    if (!line.trim()) {
      i++
      continue
    }

    // ``` code block (an unclosed fence runs to the end, as it does while a reply streams in)
    const fence = line.match(FENCE)
    if (fence) {
      const body: string[] = []
      i++
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++])
      i++
      out.push(
        <pre key={key++}>
          <code>{body.join('\n')}</code>
        </pre>,
      )
      continue
    }

    const heading = line.match(HEADING)
    if (heading) {
      out.push(
        <p key={key++} className={`md-h md-h${Math.min(heading[1].length, 3)}`}>
          {inline(heading[2])}
        </p>,
      )
      i++
      continue
    }

    if (RULE.test(line)) {
      out.push(<hr key={key++} />)
      i++
      continue
    }

    if (QUOTE.test(line)) {
      const body: string[] = []
      while (i < lines.length && QUOTE.test(lines[i])) body.push(lines[i++].match(QUOTE)![1])
      out.push(<blockquote key={key++}>{blocks(body.join('\n'))}</blockquote>)
      continue
    }

    const listStart = line.match(BULLET) ?? line.match(NUMBERED)
    if (listStart) {
      const ordered = !line.match(BULLET)
      const pattern = ordered ? NUMBERED : BULLET
      const items: ListItem[] = []
      const baseIndent = listStart[1].length
      while (i < lines.length) {
        const m = lines[i].match(BULLET) ?? lines[i].match(NUMBERED)
        if (m && m[1].length > baseIndent && items.length) {
          // indented under the previous item: one level of nesting
          items[items.length - 1].children.push({ text: m[3], children: [] })
        } else if (lines[i].match(pattern) && lines[i].match(pattern)![1].length === baseIndent) {
          items.push({ text: lines[i].match(pattern)![3], children: [] })
        } else if (lines[i].trim() && !m && items.length && /^\s+\S/.test(lines[i])) {
          // a wrapped continuation line of the previous item
          items[items.length - 1].text += '\n' + lines[i].trim()
        } else {
          break
        }
        i++
      }
      out.push(list(items, ordered, key++))
      continue
    }

    // a paragraph runs until a blank line or the start of another block
    const para: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !FENCE.test(lines[i]) &&
      !HEADING.test(lines[i]) &&
      !RULE.test(lines[i]) &&
      !QUOTE.test(lines[i]) &&
      !BULLET.test(lines[i]) &&
      !NUMBERED.test(lines[i])
    ) {
      para.push(lines[i++])
    }
    out.push(<p key={key++}>{withBreaks(para.join('\n'))}</p>)
  }
  return out
}

function list(items: ListItem[], ordered: boolean, key: number): ReactNode {
  const Tag = ordered ? 'ol' : 'ul'
  return (
    <Tag key={key}>
      {items.map((it, n) => (
        <li key={n}>
          {withBreaks(it.text)}
          {it.children.length > 0 && list(it.children, false, 0)}
        </li>
      ))}
    </Tag>
  )
}

/** Inline formatting, with single newlines kept as line breaks. */
function withBreaks(text: string): ReactNode {
  const parts = text.split('\n')
  return parts.map((p, n) => (
    <Fragment key={n}>
      {n > 0 && <br />}
      {inline(p)}
    </Fragment>
  ))
}

// Earliest match wins; each alternative captures its content in its own group.
const INLINE =
  /(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)|\*\*(?=\S)([\s\S]*?\S)\*\*|__(?=\S)([\s\S]*?\S)__(?!\w)|~~(?=\S)([\s\S]*?\S)~~|\*(?=[^\s*])([^*]*?[^\s*])\*|(?<![\w])_(?=[^\s_])([^_]*?[^\s_])_(?![\w])|\[([^\]\n]+)\]\(((?:[^()\s]|\([^()\s]*\))*)\)/

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = []
  let last = 0
  let key = 0
  // A fresh global copy per call: the calls nest (bold inside a link label, say), and a shared
  // regex's position would be reset by the inner call and loop forever.
  const re = new RegExp(INLINE.source, 'g')
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const [, , code, bold, bold2, strike, em, em2, label] = m
    if (code !== undefined) out.push(<code key={key++}>{code}</code>)
    else if (bold !== undefined || bold2 !== undefined) out.push(<strong key={key++}>{inline(bold ?? bold2)}</strong>)
    else if (strike !== undefined) out.push(<s key={key++}>{inline(strike)}</s>)
    else if (em !== undefined || em2 !== undefined) out.push(<em key={key++}>{inline(em ?? em2)}</em>)
    else if (label !== undefined) out.push(<span key={key++} className="md-link">{inline(label)}</span>)
    last = re.lastIndex
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}
