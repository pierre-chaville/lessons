/**
 * Plain-text transcript segments rendered as HTML: escaping, and the
 * <audience>…</audience> tags written by the multimodal transcription around
 * what voices other than the main speaker say.
 */

const PLAIN_TEXT_ESCAPES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }

/** Escape a plain text so it can be inserted as HTML (text and attribute values). */
export const escapePlainText = (value: string): string =>
  value.replace(/[&<>"]/g, (char) => PLAIN_TEXT_ESCAPES[char])

// The tags as they appear once the text is escaped.
const ESCAPED_AUDIENCE_TAG = /&lt;(\/?)audience&gt;/gi

export const AUDIENCE_CLASS =
  'rounded bg-amber-50 px-1 italic text-amber-800 dark:bg-amber-900/30 dark:text-amber-200 print:bg-transparent print:text-black'

/**
 * Replace the (escaped) audience tags of a rendered segment by a styled span.
 *
 * Tolerates unbalanced tags, since an intervention may straddle two segments:
 * a closing tag without opening styles the segment start, an opening tag
 * without closing styles up to the segment end. Nested/duplicate tags are ignored.
 */
export function styleAudienceTags(html: string, title: string): string {
  if (!/&lt;\/?audience&gt;/i.test(html)) return html
  const open = `<span class="${AUDIENCE_CLASS}" title="${escapePlainText(title)}">`
  const close = '</span>'
  let output = ''
  let inside = false
  let last = 0
  for (const match of html.matchAll(ESCAPED_AUDIENCE_TAG)) {
    output += html.slice(last, match.index)
    last = (match.index ?? 0) + match[0].length
    const isClosing = match[1] === '/'
    if (!isClosing && !inside) {
      output += open
      inside = true
    } else if (isClosing && inside) {
      output += close
      inside = false
    } else if (isClosing) {
      // The segment started inside an intervention.
      output = open + output + close
    }
  }
  output += html.slice(last)
  return inside ? output + close : output
}
