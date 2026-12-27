import type { ReactNode } from 'react'

type Block =
  | { kind: 'text' | 'heading'; lines: string[] }
  | { kind: 'list'; start: number | null; lines: string[] }

const BULLET = /^\s*[-*•]\s+(.+)$/
const NUMBER = /^\s*(\d{1,4})[.)]\s+(.+)$/
const HEADING = /^\s*#{1,6}\s+(.+?)\s*#*\s*$/
// Lines that only draw something: ---, ``` and |---|---|
const DECORATION = /^\s*(?:[-*_]{3,}|```.*|\|?(?:\s*:?-{3,}:?\s*\|)+(?:\s*:?-{3,}:?)?)\s*$/
const INLINE =
  /\*\*(?=\S)(.+?)(?<=\S)\*\*|(?<![\w*])\*(?=[^\s*])([^*]+?)(?<=\S)\*(?![\w*])|`([^`]+)`|!?\[([^\]]*)\]\(((?:[^()\s]|\([^()\s]*\))*)\)/g

/**
 * The simple markup that language models write. The text is not trusted, because it can repeat
 * the names of dishes: HTML stays text, images are not loaded, and links cannot be clicked.
 */
export default function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      {readBlocks(text).map((block, index) => {
        if (block.kind === 'list') {
          const items = block.lines.map((line, index) => <li key={index}>{inline(line)}</li>)
          return block.start === null ? (
            <ul key={index}>{items}</ul>
          ) : (
            <ol key={index} start={block.start}>
              {items}
            </ol>
          )
        }
        const content = inline(block.lines.join('\n'))
        // Not a real heading, because the model does not know the outline of the page.
        return <p key={index}>{block.kind === 'heading' ? <strong>{content}</strong> : content}</p>
      })}
    </div>
  )
}

function readBlocks(text: string): Block[] {
  const blocks: Block[] = []
  let open: Block | null = null

  function add(block: Block) {
    const isSame =
      open?.kind === block.kind &&
      block.kind !== 'heading' &&
      (open.kind !== 'list' ||
        (open.start === null) === (block.kind === 'list' && block.start === null))
    if (isSame) open!.lines.push(...block.lines)
    else blocks.push((open = block))
  }

  for (const line of text.split(/\r?\n/)) {
    if (DECORATION.test(line)) {
      open = null
      continue
    }
    if (!line.trim()) {
      // A list may have empty lines between its items.
      if ((open as Block | null)?.kind !== 'list') open = null
      continue
    }
    const heading = HEADING.exec(line)
    const bullet = BULLET.exec(line)
    const number = NUMBER.exec(line)
    if (heading) add({ kind: 'heading', lines: [heading[1]] })
    else if (bullet) add({ kind: 'list', start: null, lines: [bullet[1]] })
    else if (number) add({ kind: 'list', start: Number(number[1]), lines: [number[2]] })
    else add({ kind: 'text', lines: [plain(line)] })
  }
  return blocks
}

/** Quotes and table rows are shown as normal text. */
function plain(line: string): string {
  const text = line.trim().replace(/^>\s?/, '')
  if (!/^\|.*\|$/.test(text)) return text
  return text
    .slice(1, -1)
    .split('|')
    .map((cell) => cell.trim())
    .filter(Boolean)
    .join(' · ')
}

function inline(text: string): ReactNode[] {
  const parts: ReactNode[] = []
  let end = 0
  for (const match of text.matchAll(INLINE)) {
    const [all, bold, italic, code, label, address] = match
    parts.push(text.slice(end, match.index))
    end = match.index + all.length
    const key = match.index
    if (bold !== undefined) parts.push(<strong key={key}>{inline(bold)}</strong>)
    else if (italic !== undefined) parts.push(<em key={key}>{italic}</em>)
    else if (code !== undefined) parts.push(<code key={key}>{code}</code>)
    else parts.push(/^https?:/i.test(address) ? `${label} (${address})` : label)
  }
  parts.push(text.slice(end))
  return parts
}
