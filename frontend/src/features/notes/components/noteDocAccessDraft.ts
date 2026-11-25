import type { AccessCandidate, AccessMember, PermissionFunctionRow } from '@/features/access/components/PermissionPanelView'
import type {
  NoteDocAccessSubjectType, NoteDocResourceAccessGrantItem, NoteDocResourceAccessGrantUpdate, NoteDocResourceAccessResponse,
} from '@/api/noteDocAccess'

type OwnRole = NoteDocResourceAccessGrantItem['role']
export interface AccessSubjectDraft {
  key: string
  subjectType: NoteDocAccessSubjectType
  username: string
  label: string
  userId?: number | null
  own: OwnRole | null
  inherited: 'viewer' | 'editor' | null
  graphs: string[]
}

const signedIn = { key: 'authenticated', label: '注册用户' }
const guest = { key: 'anonymous', label: '游客' }
const effective = (item: AccessSubjectDraft) => item.own ?? item.inherited
const canView = (item: AccessSubjectDraft) => ['viewer', 'editor', 'manager'].includes(effective(item) ?? '')
const canEdit = (item: AccessSubjectDraft) => ['editor', 'manager'].includes(effective(item) ?? '')
const isDenied = (item: AccessSubjectDraft) => item.own === 'deny' && item.subjectType === 'user'

function fromGrant(grant: Pick<NoteDocResourceAccessGrantItem, 'subject_type' | 'subject_key' | 'subject_user_id' | 'username' | 'nickname'>): AccessSubjectDraft {
  const label = grant.subject_type === 'anonymous' ? guest.label : grant.subject_type === 'authenticated' ? signedIn.label
    : grant.nickname ? `${grant.nickname}（${grant.username}）` : grant.username
  return { key: grant.subject_key, subjectType: grant.subject_type, username: grant.username, label,
    userId: grant.subject_user_id, own: null, inherited: null, graphs: [] }
}

export function accessSubjects(detail: NoteDocResourceAccessResponse) {
  const subjects = new Map<string, AccessSubjectDraft>()
  for (const grant of detail.inherited_grants ?? []) {
    subjects.set(grant.subject_key, { ...fromGrant(grant), inherited: grant.role, graphs: grant.graphs.map(graph => graph.title || `#${graph.id}`) })
  }
  for (const grant of detail.grants) {
    subjects.set(grant.subject_key, { ...(subjects.get(grant.subject_key) ?? fromGrant(grant)), own: grant.role })
  }
  return [...subjects.values()]
}

function member(subject: AccessSubjectDraft, hint = ''): AccessMember {
  const inherited = subject.own === null
  return { key: subject.key, label: subject.label, inherited, hint: (inherited ? `继承自图：${subject.graphs.join('、')}` : hint) || undefined }
}

export function accessRows(subjects: AccessSubjectDraft[]): PermissionFunctionRow[] {
  const rows: PermissionFunctionRow[] = [
    { id: 'view', label: '查看', description: '可以打开和阅读', shared: [signedIn, guest],
      members: subjects.filter(canView).map(item => member(item, canEdit(item) ? '含于编辑' : '')) },
    { id: 'edit', label: '编辑', description: '可以修改正文（含查看）', shared: [signedIn],
      members: subjects.filter(canEdit).map(item => member(item, item.own === 'manager' ? '可管理' : '')) },
  ]
  if (subjects.some(isDenied)) rows.push({ id: 'deny', label: '禁止访问', description: '即使属于注册用户、游客或继承自图也不能打开',
    shared: [], placeholder: '添加禁止', members: subjects.filter(isDenied).map(item => member(item)) })
  return rows
}

export function addAccessMember(subjects: AccessSubjectDraft[], row: string, candidate: AccessCandidate) {
  const before = subjects.find(subject => subject.key === candidate.key)
  const item: AccessSubjectDraft = before ?? {
    key: candidate.key, subjectType: candidate.key === 'anonymous' || candidate.key === 'authenticated' ? candidate.key : 'user',
    username: candidate.username ?? '', label: candidate.label, userId: candidate.userId, own: null, inherited: null, graphs: [],
  }
  // A manager stays a manager, and editing already includes viewing.
  let own = item.own
  if (row === 'deny' && item.subjectType === 'user') own = 'deny'
  if (row === 'edit' && item.own !== 'manager') own = 'editor'
  if (row === 'view' && !canView(item)) own = 'viewer'
  if (own === item.own) return subjects
  const updated = { ...item, own }
  return before ? subjects.map(subject => subject === before ? updated : subject) : [...subjects, updated]
}

export function removeAccessMember(subjects: AccessSubjectDraft[], row: string, key: string) {
  return subjects.flatMap(item => {
    if (item.key !== key) return [item]
    // An inherited viewer's removal requires an own deny. Editing can be
    // removed by an own viewer role unless the inherited role already suffices.
    let own = item.own
    if (row === 'deny') own = null
    if (row === 'view') own = item.inherited ? 'deny' : null
    if (row === 'edit') own = item.inherited === 'viewer' ? null : 'viewer'
    return own || item.inherited ? [{ ...item, own }] : []
  })
}

export function accessUpdates(subjects: AccessSubjectDraft[]): NoteDocResourceAccessGrantUpdate[] {
  return subjects.flatMap(({ own, subjectType, username, userId }): NoteDocResourceAccessGrantUpdate[] => {
    if (!own) return []
    if (subjectType !== 'user') return [{ subject_type: subjectType, role: own }]
    return [{ subject_type: 'user', username: username || undefined, subject_user_id: userId ?? null, role: own }]
  })
}
