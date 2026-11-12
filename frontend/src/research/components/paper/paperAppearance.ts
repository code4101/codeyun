/** Shared display policy for paper titles, inline citations and bibliography entries.
 * Venue colour follows the current CCF catalogue: A red, B purple, C green.
 * Missing or unranked venues stay neutral. Age only changes lightness.
 */
export interface VenueLike { name: string; workshop?: boolean }
interface MetricsLike { venue?: VenueLike | null }
export type PaperGroup = 'a' | 'b' | 'c' | 'unknown'

interface VenueRule { group: Exclude<PaperGroup, 'unknown'>; label: string; pattern: RegExp }

/** CCF 2026 catalogue. Rules cover the AI catalogue plus adjacent venues used by agent and web research.
 * Findings, workshops, demos and companion tracks do not inherit the main-conference rank. */
const RULES: VenueRule[] = [
  // A: artificial intelligence
  { group: 'a', label: 'AAAI', pattern: /\bAAAI\b|AAAI Conference on Artificial Intelligence/i },
  { group: 'a', label: 'NeurIPS', pattern: /\bNeurIPS\b|\bNIPS\b|Conference on Neural Information Processing Systems|Neural Information Processing Systems/i },
  { group: 'a', label: 'ACL', pattern: /\bACL\b|Annual Meeting of the Association for Computational Linguistics/i },
  { group: 'a', label: 'CVPR', pattern: /\bCVPR\b|Computer Vision and Pattern Recognition Conference/i },
  { group: 'a', label: 'ICCV', pattern: /\bICCV\b|International Conference on Computer Vision(?! and)/i },
  { group: 'a', label: 'ICML', pattern: /\bICML\b|International Conference on Machine Learning/i },
  { group: 'a', label: 'ICLR', pattern: /\bICLR\b|International Conference on Learning Representations/i },

  // A: web, data, multimedia, HCI and software engineering
  { group: 'a', label: 'WWW', pattern: /\bWWW\b|The Web Conference|International (?:World Wide Web|Web) Conference/i },
  { group: 'a', label: 'SIGMOD', pattern: /\bSIGMOD\b|ACM SIGMOD/i },
  { group: 'a', label: 'KDD', pattern: /\bKDD\b|ACM SIGKDD/i },
  { group: 'a', label: 'SIGIR', pattern: /\bSIGIR\b|ACM SIGIR/i },
  { group: 'a', label: 'VLDB', pattern: /\bVLDB\b|Very Large Data Bases/i },
  { group: 'a', label: 'ICDE', pattern: /\bICDE\b|International Conference on Data Engineering/i },
  { group: 'a', label: 'ACM MM', pattern: /ACM Multimedia|ACM\s+MM/i },
  { group: 'a', label: 'SIGGRAPH', pattern: /\bSIGGRAPH\b/i },
  { group: 'a', label: 'CSCW', pattern: /\bCSCW\b|Computer-Supported Cooperative Work/i },
  { group: 'a', label: 'CHI', pattern: /\bCHI\b|Human Factors in Computing Systems/i },
  { group: 'a', label: 'UbiComp', pattern: /\bUbiComp\b|Ubiquitous Computing/i },
  { group: 'a', label: 'UIST', pattern: /\bUIST\b|User Interface Software and Technology/i },
  { group: 'a', label: 'ICSE', pattern: /\bICSE\b|International Conference on Software Engineering/i },
  { group: 'a', label: 'FSE', pattern: /\bFSE\b|Foundations of Software Engineering/i },
  { group: 'a', label: 'ASE', pattern: /\bASE\b|Automated Software Engineering/i },
  { group: 'a', label: 'ISSTA', pattern: /\bISSTA\b|Software Testing and Analysis/i },

  // B: artificial intelligence
  { group: 'b', label: 'COLT', pattern: /\bCOLT\b|Conference on Computational Learning Theory/i },
  { group: 'b', label: 'EMNLP', pattern: /\bEMNLP\b|Empirical Methods in Natural Language Processing/i },
  { group: 'b', label: 'ECAI', pattern: /\bECAI\b|European Conference on Artificial Intelligence/i },
  { group: 'b', label: 'ECCV', pattern: /\bECCV\b|European Conference on Computer Vision/i },
  { group: 'b', label: 'ICRA', pattern: /\bICRA\b|International Conference on Robotics and Automation/i },
  { group: 'b', label: 'ICAPS', pattern: /\bICAPS\b|International Conference on Automated Planning and Scheduling/i },
  { group: 'b', label: 'ICCBR', pattern: /\bICCBR\b|International Conference on Case-Based Reasoning/i },
  { group: 'b', label: 'COLING', pattern: /\bCOLING\b|International Conference on Computational Linguistics/i },
  { group: 'b', label: 'KR', pattern: /\bKR\b|Principles of Knowledge Representation and Reasoning/i },
  { group: 'b', label: 'UAI', pattern: /\bUAI\b|Conference on Uncertainty in Artificial Intelligence/i },
  { group: 'b', label: 'AAMAS', pattern: /\bAAMAS\b|Autonomous Agents and Multi-Agent Systems/i },
  { group: 'b', label: 'PPSN', pattern: /\bPPSN\b|Parallel Problem Solving from Nature/i },
  { group: 'b', label: 'NAACL', pattern: /\bNAACL\b|North American Chapter of the Association for Computational Linguistics/i },
  { group: 'b', label: 'IJCAI', pattern: /\bIJCAI\b|International Joint Conference on Artificial Intelligence/i },

  // C: artificial intelligence
  { group: 'c', label: 'AISTATS', pattern: /\bAISTATS\b|Artificial Intelligence and Statistics/i },
  { group: 'c', label: 'ACCV', pattern: /\bACCV\b|Asian Conference on Computer Vision/i },
  { group: 'c', label: 'ACML', pattern: /\bACML\b|Asian Conference on Machine Learning/i },
  { group: 'c', label: 'BMVC', pattern: /\bBMVC\b|British Machine Vision Conference/i },
  { group: 'c', label: 'NLPCC', pattern: /\bNLPCC\b|Natural Language Processing and Chinese Computing/i },
  { group: 'c', label: 'CoNLL', pattern: /\bCoNLL\b|Conference on Computational Natural Language Learning/i },
  { group: 'c', label: 'GECCO', pattern: /\bGECCO\b|Genetic and Evolutionary Computation Conference/i },
  { group: 'c', label: 'ICTAI', pattern: /\bICTAI\b|Tools with Artificial Intelligence/i },
  { group: 'c', label: 'IROS', pattern: /\bIROS\b|Intelligent Robots and Systems/i },
  { group: 'c', label: 'ALT', pattern: /\bALT\b|Algorithmic Learning Theory/i },
  { group: 'c', label: 'ICANN', pattern: /\bICANN\b|Artificial Neural Networks/i },
  { group: 'c', label: 'FG', pattern: /\bFG\b|Automatic Face and Gesture Recognition/i },
  { group: 'c', label: 'ICDAR', pattern: /\bICDAR\b|Document Analysis and Recognition/i },
  { group: 'c', label: 'ILP', pattern: /\bILP\b|Inductive Logic Programming/i },
  { group: 'c', label: 'KSEM', pattern: /\bKSEM\b|Knowledge Science, Engineering and Management/i },
  { group: 'c', label: 'ICONIP', pattern: /\bICONIP\b|Neural Information Processing/i },
  { group: 'c', label: 'ICPR', pattern: /\bICPR\b|International Conference on Pattern Recognition/i },
  { group: 'c', label: 'IJCB', pattern: /\bIJCB\b|International Joint Conference on Biometrics/i },
  { group: 'c', label: 'IJCNN', pattern: /\bIJCNN\b|International Joint Conference on Neural Networks/i },
  { group: 'c', label: 'PRICAI', pattern: /\bPRICAI\b|Pacific Rim International Conference on Artificial Intelligence/i },

  // A/B/C journals from the CCF artificial-intelligence catalogue
  { group: 'a', label: 'AI', pattern: /\bAI\b|Artificial Intelligence/i },
  { group: 'a', label: 'TPAMI', pattern: /\bTPAMI\b|Transactions on Pattern Analysis and Machine Intelligence/i },
  { group: 'a', label: 'IJCV', pattern: /\bIJCV\b|International Journal of Computer Vision/i },
  { group: 'a', label: 'JMLR', pattern: /\bJMLR\b|Journal of Machine Learning Research/i },
  { group: 'b', label: 'AAMAS', pattern: /Autonomous Agents and Multi-Agent Systems/i },
  { group: 'b', label: 'Computational Linguistics', pattern: /Computational Linguistics/i },
  { group: 'b', label: 'CVIU', pattern: /\bCVIU\b|Computer Vision and Image Understanding/i },
  { group: 'b', label: 'DKE', pattern: /\bDKE\b|Data & Knowledge Engineering/i },
  { group: 'b', label: 'TACL', pattern: /\bTACL\b|Transactions of the Association for Computational Linguistics/i },
  { group: 'b', label: 'TASLP', pattern: /\bTASLP\b|Transactions on Audio, Speech and Language Processing/i },
  { group: 'b', label: 'TNNLS', pattern: /\bTNNLS\b|Transactions on Neural Networks and Learning Systems/i },
  { group: 'b', label: 'JAIR', pattern: /\bJAIR\b|Journal of Artificial Intelligence Research/i },
  { group: 'b', label: 'PR', pattern: /\bPR\b|Pattern Recognition/i },
  { group: 'c', label: 'Applied Intelligence', pattern: /Applied Intelligence/i },
  { group: 'c', label: 'ESWA', pattern: /\bESWA\b|Expert Systems with Applications/i },
  { group: 'c', label: 'KBS', pattern: /\bKBS\b|Knowledge-Based Systems/i },
  { group: 'c', label: 'Neurocomputing', pattern: /Neurocomputing/i },
  { group: 'c', label: 'IVC', pattern: /\bIVC\b|Image and Vision Computing/i },
  { group: 'c', label: 'NCA', pattern: /\bNCA\b|Neural Computing and Applications/i },
  { group: 'c', label: 'Soft Computing', pattern: /Soft Computing/i },
]

const NON_MAIN_TRACK = /workshop|findings|companion|demo(?:\s+track)?|student abstract|doctoral consortium|tutorial/i
const rankCache = new Map<string, VenueRule | null>()

function matchVenue(v?: VenueLike | null): VenueRule | null {
  if (!v || v.workshop) return null
  const name = v.name.trim().replace(/\s+/g, ' ')
  if (!name || NON_MAIN_TRACK.test(name)) return null
  const key = name.toLowerCase()
  if (rankCache.has(key)) return rankCache.get(key) ?? null
  // The cache is bounded because paper libraries may accumulate many one-off publication names.
  if (rankCache.size >= 512) rankCache.clear()
  const rule = RULES.find(({ pattern }) => pattern.test(name)) ?? null
  rankCache.set(key, rule)
  return rule
}

export function venueRank(v?: VenueLike | null): PaperGroup {
  return matchVenue(v)?.group ?? 'unknown'
}

/** Kept for the existing “顶会” badge: only a CCF A venue qualifies. */
export function topVenue(v?: VenueLike | null): string | null {
  const rule = matchVenue(v)
  return rule?.group === 'a' ? rule.label : null
}

const PALETTE: Record<PaperGroup, [number[], number[]]> = {
  a: [[153, 27, 27], [176, 73, 73]],
  b: [[126, 34, 206], [137, 95, 168]],
  c: [[21, 101, 52], [62, 125, 82]],
  unknown: [[55, 65, 81], [101, 109, 120]],
}

export function paperAppearance(metrics?: MetricsLike | null, venue?: VenueLike | string | null,
  year?: number | string | null, now = new Date().getFullYear()) {
  const v = typeof venue === 'string'
    ? (metrics?.venue ?? (venue.trim() ? { name: venue } : null))
    : venue ?? metrics?.venue
  const group = v ? venueRank(v) : 'unknown'
  const match = String(year ?? '').match(/^(\d{4})(?:$|[-/])/)
  const published = match && Number(match[1]) >= 1800 ? Number(match[1]) : null
  const age = published === null ? 0 : Math.max(0, now - published)
  const t = Math.min(age / 12, 1)
  const [dark, light] = PALETTE[group]
  const color = `rgb(${dark.map((v, i) => Math.round(v + (light[i]! - v) * t)).join(', ')})`
  return {
    group,
    color,
    title: v ? `${v.name}${published === null ? '' : ` · ${published} 年`}` : '发表信息未确认',
    style: { color },
    year: published,
  }
}
