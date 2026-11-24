import type { GithubProjectUpsertRequest } from '@/api/githubProjects'

const repositoryName = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/
const compactInput = /^(\d+)\s+(\S+)$/

function stringValue(value: unknown) { return typeof value === 'string' ? value.trim() : '' }

function numberValue(value: unknown) {
  if (typeof value !== 'string' && typeof value !== 'number') return 0
  const number = Number(value)
  return Number.isSafeInteger(number) && number > 0 ? number : 0
}

export function parseProjectInput(raw: string): GithubProjectUpsertRequest | null {
  const text = raw.trim()
  if (text.startsWith('{')) {
    try {
      const source = JSON.parse(text) as Record<string, unknown>
      const id = numberValue(source.id)
      const name = stringValue(source.full_name)
      if (!id || !repositoryName.test(name)) return null

      const license = source.license as { spdx_id?: unknown } | null | undefined
      return {
        github_repo_id: id,
        full_name: name,
        html_url: stringValue(source.html_url),
        default_branch: stringValue(source.default_branch),
        description: stringValue(source.description),
        homepage: stringValue(source.homepage),
        language: stringValue(source.language),
        license_spdx_id: stringValue(license?.spdx_id),
        topics: Array.isArray(source.topics) ? source.topics.map(stringValue).filter(Boolean) : [],
        stars: numberValue(source.stargazers_count),
        forks: numberValue(source.forks_count),
        open_issues: numberValue(source.open_issues_count),
        archived: source.archived === true,
        disabled: source.disabled === true,
        private: source.private === true,
        created_at: stringValue(source.created_at),
        pushed_at: stringValue(source.pushed_at),
        updated_at: stringValue(source.updated_at),
        source: { source_type: 'manual', source_label: '手工粘贴' },
      }
    } catch {
      return null
    }
  }

  const match = compactInput.exec(text)
  if (!match) return null
  const id = numberValue(match[1])
  const name = match[2] ?? ''
  if (!id || !repositoryName.test(name)) return null
  return {
    github_repo_id: id,
    full_name: name,
    html_url: `https://github.com/${name}`,
    default_branch: 'main',
    source: { source_type: 'manual', source_label: '手工录入' },
  }
}

export function githubProjectHref(name: string, savedUrl: string) {
  try {
    const url = new URL(savedUrl)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url.href
  } catch { /* Older records may only have the full name. */ }
  return repositoryName.test(name) ? `https://github.com/${name}` : undefined
}
