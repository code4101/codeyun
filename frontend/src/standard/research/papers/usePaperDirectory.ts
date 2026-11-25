import { useEffect, useMemo, useRef, useState } from 'react'
import { errorMessage, http } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import { discoveryPath, type DiscoveryPaper, type PaperDirectory, type PaperGroup } from './paperDiscoveryData'

export function usePaperDirectory(account: AccountSession, group: PaperGroup) {
  const [directories, setDirectories] = useState<Partial<Record<PaperGroup, PaperDirectory>>>({})
  const [counts, setCounts] = useState<Record<PaperGroup, number>>()
  const [failed, setFailed] = useState<{ group: PaperGroup; message: string }>()
  const [attempt, setAttempt] = useState(0)
  const [membershipError, setMembershipError] = useState('')
  const [pending, setPending] = useState('')
  const mutation = useRef<AbortController>(undefined)
  const revision = useRef(0)
  const directory = directories[group]

  useEffect(() => {
    if (directory) return
    const request = new AbortController()
    const generation = account.getGeneration()
    const readRevision = revision.current
    const current = () => !request.signal.aborted && generation === account.getGeneration()
      && readRevision === revision.current
    void http.get<PaperDirectory>(discoveryPath, { params: { group }, signal: request.signal }).then(
      ({ data }) => {
        if (!current()) return
        setDirectories(previous => ({ ...previous, [group]: data }))
        const mine = data.items.filter(paper => paper.mine).length
        setCounts(data.counts ?? { mine, references: data.items.length - mine })
        setFailed(undefined)
      },
      error => { if (current()) setFailed({ group, message: errorMessage(error) }) },
    )
    return () => request.abort()
  }, [account, group, directory, attempt])

  useEffect(() => () => mutation.current?.abort(), [])

  async function toggle(paper: DiscoveryPaper) {
    if (mutation.current) return
    const request = new AbortController()
    const generation = account.getGeneration()
    const current = () => !request.signal.aborted && generation === account.getGeneration()
    mutation.current = request
    setPending(paper.id)
    setMembershipError('')
    try {
      await http.put(`${discoveryPath}/${encodeURIComponent(paper.id)}/membership`, { mine: !paper.mine }, { signal: request.signal })
      if (!current()) return
      // Both groups and their counts are server-owned. A read begun before the
      // write cannot refill either group with an older membership snapshot.
      revision.current += 1
      setDirectories({})
      setFailed(undefined)
      setAttempt(value => value + 1)
    } catch (error) {
      if (current()) setMembershipError(errorMessage(error))
    } finally {
      mutation.current = undefined
      if (current()) setPending('')
    }
  }

  const error = !directory && failed?.group === group ? failed.message : ''
  const papers = useMemo(() => [...new Map(Object.values(directories).flatMap(data =>
    data.items.map(paper => [paper.id, paper] as const))).values()], [directories])

  return {
    papers, counts, error, membershipError, pending, loading: !directory && !error, toggle,
    retry() {
      setFailed(undefined)
      setAttempt(value => value + 1)
    },
  }
}
