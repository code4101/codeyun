const isLegacyLakeHtml = (html: string) => (
    /<!DOCTYPE\s+lake/i.test(html)
    || /data-lake-id\s*=/i.test(html)
    || /class=["'][^"']*lake-/i.test(html)
    || /name=["']doc-version["']/i.test(html)
)

const sanitizeLegacyLakeHtml = (html: string) => {
    const source = String(html || '')
    if (!source || !isLegacyLakeHtml(source)) return source

    const stripped = source
        .replace(/<!DOCTYPE[^>]*>/gi, '')
        .replace(/<meta\b[^>]*>/gi, '')
        .trim()

    if (typeof DOMParser === 'undefined') return stripped || '<p><br></p>'

    try {
        const doc = new DOMParser().parseFromString(stripped, 'text/html')
        doc.body.querySelectorAll('script, style, link, meta, title').forEach(el => el.remove())
        doc.body.querySelectorAll<HTMLElement>('*').forEach(el => {
            Array.from(el.attributes).forEach(attr => {
                const name = attr.name.toLowerCase()
                if (
                    name === 'id'
                    || name === 'fid'
                    || name === 'list'
                    || name === 'spellcheck'
                    || name === 'data-lake-id'
                    || name.startsWith('data-lake-')
                ) {
                    el.removeAttribute(attr.name)
                }
            })

            const classAttr = el.getAttribute('class')
            if (classAttr) {
                const classes = classAttr.split(/\s+/).filter(name => name && !name.startsWith('lake-'))
                if (classes.length) el.setAttribute('class', classes.join(' '))
                else el.removeAttribute('class')
            }
        })
        return doc.body.innerHTML.trim() || '<p><br></p>'
    } catch {
        return stripped || '<p><br></p>'
    }
}

const normalizeAdjacentInlineSpans = (html: string) => {
    const source = String(html || '')
    if (!source || !source.includes('<span')) return source
    if (typeof DOMParser === 'undefined') return source

    const sameAttributes = (left: Element, right: Element) => {
        const leftAttrs = Array.from(left.attributes)
            .map(attr => [attr.name, attr.value] as const)
            .sort(([a], [b]) => a.localeCompare(b))
        const rightAttrs = Array.from(right.attributes)
            .map(attr => [attr.name, attr.value] as const)
            .sort(([a], [b]) => a.localeCompare(b))
        if (leftAttrs.length !== rightAttrs.length) return false
        return leftAttrs.every(([name, value], index) => {
            const [rightName, rightValue] = rightAttrs[index]
            return name === rightName && value === rightValue
        })
    }

    const mergeIntoLeft = (left: Element, right: Element) => {
        while (right.firstChild) left.appendChild(right.firstChild)
        right.remove()
    }

    const visit = (element: Element) => {
        Array.from(element.children).forEach(visit)
        let node: ChildNode | null = element.firstChild
        while (node) {
            const next = node.nextSibling
            if (
                next
                && node.nodeType === Node.ELEMENT_NODE
                && next.nodeType === Node.ELEMENT_NODE
                && (node as Element).tagName.toLowerCase() === 'span'
                && (next as Element).tagName.toLowerCase() === 'span'
                && sameAttributes(node as Element, next as Element)
            ) {
                mergeIntoLeft(node as Element, next as Element)
                continue
            }
            node = next
        }
    }

    try {
        const doc = new DOMParser().parseFromString(source, 'text/html')
        Array.from(doc.body.children).forEach(visit)
        return doc.body.innerHTML || source
    } catch {
        return source
    }
}

export const normalizeEditorInputHtml = (html: string) => normalizeAdjacentInlineSpans(sanitizeLegacyLakeHtml(html))
