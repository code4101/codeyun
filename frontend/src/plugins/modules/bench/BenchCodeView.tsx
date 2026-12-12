import React, { useMemo } from 'react'

type TokenType =
  | 'plain'
  | 'comment'
  | 'string'
  | 'number'
  | 'keyword'
  | 'literal'
  | 'function'
  | 'property'
  | 'tag'
  | 'attr'
  | 'variable'
  | 'operator'
  | 'punctuation'
  | 'link'
  | 'emphasis'

type Language =
  | 'plain'
  | 'python'
  | 'json'
  | 'yaml'
  | 'toml'
  | 'shell'
  | 'javascript'
  | 'typescript'
  | 'html'
  | 'css'
  | 'docker'
  | 'markdown'
  | 'clike'
  | 'ruby'
  | 'sql'
  | 'ini'

interface Rule {
  type: TokenType
  re: RegExp
}

interface Token {
  type: TokenType
  text: string
}

/** 超过这个长度就退回纯文本，避免大文件预览卡顿。 */
const MAX_HIGHLIGHT = 200_000

function words(type: TokenType, values: readonly string[], flags = ''): Rule {
  return { type, re: new RegExp(`\\b(?:${values.join('|')})\\b`, `y${flags}`) }
}

const pythonRules: Rule[] = [
  { type: 'comment', re: /#[^\n]*/y },
  { type: 'string', re: /(?:[rRbBuUfF]{0,2})(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')/y },
  { type: 'property', re: /@[A-Za-z_][\w.]*/y },
  words('keyword', ['and', 'as', 'assert', 'async', 'await', 'break', 'case', 'class', 'continue', 'def',
    'del', 'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is',
    'lambda', 'match', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with', 'yield']),
  words('literal', ['None', 'True', 'False']),
  { type: 'number', re: /\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b/y },
  { type: 'function', re: /\b[A-Za-z_]\w*(?=\s*\()/y },
  { type: 'operator', re: /[=+\-*/%<>!&|^~]+/y },
  { type: 'punctuation', re: /[{}[\]().,:;]/y },
]

const jsonRules: Rule[] = [
  { type: 'property', re: /"(?:\\.|[^"\\])*"(?=\s*:)/y },
  { type: 'string', re: /"(?:\\.|[^"\\])*"/y },
  { type: 'number', re: /-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b/y },
  words('literal', ['true', 'false', 'null']),
  { type: 'punctuation', re: /[{}[\],:]/y },
]

const yamlRules: Rule[] = [
  { type: 'comment', re: /#[^\n]*/y },
  { type: 'string', re: /"(?:\\.|[^"\\\n])*"|'(?:''|[^'\n])*'/y },
  { type: 'property', re: /[A-Za-z_][\w.-]*(?=\s*:)/y },
  words('literal', ['true', 'false', 'null', 'yes', 'no', 'on', 'off'], 'i'),
  { type: 'number', re: /-?\b\d+(?:\.\d+)?\b/y },
  { type: 'punctuation', re: /[\[\]{},:|-]/y },
]

const tomlRules: Rule[] = [
  { type: 'comment', re: /#[^\n]*/y },
  { type: 'string', re: /"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/y },
  { type: 'keyword', re: /\[[^\]\n]+\]/y },
  { type: 'property', re: /[A-Za-z_][\w.-]*(?=\s*=)/y },
  words('literal', ['true', 'false']),
  { type: 'number', re: /-?\b\d+(?:\.\d+)?\b/y },
  { type: 'punctuation', re: /[{}[\],=.]/y },
]

const shellRules: Rule[] = [
  { type: 'comment', re: /#[^\n]*/y },
  { type: 'string', re: /"(?:\\.|[^"\\])*"|'[^']*'/y },
  { type: 'variable', re: /\$(?:\{[^}\n]+\}|[A-Za-z_]\w*|\d+|[@#?$!*-])/y },
  words('keyword', ['if', 'then', 'else', 'elif', 'fi', 'for', 'in', 'do', 'done', 'while', 'case', 'esac',
    'function', 'return', 'export', 'local', 'readonly', 'set', 'unset', 'shift', 'source', 'echo', 'cd',
    'pwd', 'exit']),
  { type: 'number', re: /\b\d+(?:\.\d+)?\b/y },
  { type: 'operator', re: /[|&;=<>!+\-*/%]+/y },
  { type: 'punctuation', re: /[{}[\]().,:]/y },
]

const javascriptRules: Rule[] = [
  { type: 'comment', re: /\/\/[^\n]*|\/\*[\s\S]*?\*\//y },
  { type: 'string', re: /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`/y },
  words('keyword', ['const', 'let', 'var', 'function', 'return', 'if', 'else', 'for', 'while', 'do', 'switch',
    'case', 'break', 'continue', 'new', 'class', 'extends', 'import', 'export', 'from', 'default', 'async',
    'await', 'try', 'catch', 'finally', 'throw', 'typeof', 'instanceof', 'in', 'of', 'this', 'super',
    'interface', 'type', 'enum', 'implements', 'public', 'private', 'protected', 'readonly', 'as',
    'satisfies', 'void', 'yield']),
  words('literal', ['true', 'false', 'null', 'undefined']),
  { type: 'number', re: /\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b/y },
  { type: 'function', re: /\b[A-Za-z_$][\w$]*(?=\s*\()/y },
  { type: 'property', re: /\b[A-Za-z_$][\w$]*(?=\s*:)/y },
  { type: 'operator', re: /[=+\-*/%<>!&|^~?]+/y },
  { type: 'punctuation', re: /[{}[\]().,:;]/y },
]

const clikeRules: Rule[] = [
  { type: 'comment', re: /\/\/[^\n]*|\/\*[\s\S]*?\*\//y },
  { type: 'string', re: /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`/y },
  words('keyword', ['auto', 'break', 'case', 'char', 'const', 'continue', 'default', 'do', 'double', 'else',
    'enum', 'extern', 'float', 'for', 'goto', 'if', 'inline', 'int', 'long', 'register', 'restrict', 'return',
    'short', 'signed', 'sizeof', 'static', 'struct', 'switch', 'typedef', 'union', 'unsigned', 'void',
    'volatile', 'while', 'class', 'public', 'private', 'protected', 'namespace', 'using', 'template',
    'typename', 'virtual', 'override', 'final', 'constexpr', 'nullptr', 'import', 'package', 'func', 'var',
    'let', 'fn', 'impl', 'trait', 'pub', 'crate', 'use', 'mod', 'match', 'self', 'super', 'async', 'await',
    'try', 'catch', 'throw', 'new', 'extends', 'implements', 'interface', 'record', 'yield', 'val']),
  words('literal', ['true', 'false', 'null', 'nil']),
  { type: 'number', re: /\b(?:0[xX][0-9a-fA-F]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b/y },
  { type: 'function', re: /\b[A-Za-z_]\w*(?=\s*\()/y },
  { type: 'property', re: /\b[A-Za-z_]\w*(?=\s*:)/y },
  { type: 'operator', re: /[=+\-*/%<>!&|^~?]+/y },
  { type: 'punctuation', re: /[{}[\]().,:;]/y },
]

const htmlRules: Rule[] = [
  { type: 'comment', re: /<!--[\s\S]*?-->/y },
  { type: 'keyword', re: /<!DOCTYPE[^>]*>/iy },
  { type: 'tag', re: /<\/?[A-Za-z][\w:-]*/y },
  { type: 'attr', re: /\b[A-Za-z_:][\w:.-]*(?=\s*=)/y },
  { type: 'string', re: /"[^"]*"|'[^']*'/y },
  { type: 'punctuation', re: /[<>/=]+/y },
]

const cssRules: Rule[] = [
  { type: 'comment', re: /\/\*[\s\S]*?\*\//y },
  { type: 'string', re: /"[^"]*"|'[^']*'/y },
  { type: 'keyword', re: /@[A-Za-z-]+/y },
  { type: 'property', re: /\b[-A-Za-z]+(?=\s*:)/y },
  { type: 'literal', re: /#[0-9a-fA-F]{3,8}\b/y },
  { type: 'number', re: /\b\d+(?:\.\d+)?(?:px|em|rem|%|vh|vw|vmin|vmax|s|ms|deg|fr)?\b/y },
  { type: 'function', re: /\b[-A-Za-z]+(?=\()/y },
  { type: 'punctuation', re: /[{}:;,.]/y },
]

const dockerRules: Rule[] = [
  { type: 'comment', re: /#[^\n]*/y },
  { type: 'string', re: /"(?:\\.|[^"\\])*"|'[^']*'/y },
  { type: 'variable', re: /\$(?:\{[^}\n]+\}|[A-Za-z_]\w*)/y },
  words('keyword', ['FROM', 'RUN', 'CMD', 'COPY', 'ADD', 'ENV', 'ARG', 'WORKDIR', 'EXPOSE', 'ENTRYPOINT',
    'VOLUME', 'USER', 'LABEL', 'SHELL', 'HEALTHCHECK', 'ONBUILD', 'STOPSIGNAL', 'MAINTAINER']),
  { type: 'operator', re: /=/y },
  { type: 'punctuation', re: /[{}[\],:]/y },
]

const markdownRules: Rule[] = [
  { type: 'string', re: /```[\s\S]*?```/y },
  { type: 'string', re: /`[^`\n]+`/y },
  { type: 'keyword', re: /#{1,6}[^\n]*/y },
  { type: 'link', re: /\[[^\]]*\]\([^)]*\)/y },
  { type: 'emphasis', re: /\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|_[^_\n]+_/y },
]

const rubyRules: Rule[] = [
  { type: 'comment', re: /#[^\n]*/y },
  { type: 'string', re: /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'/y },
  words('keyword', ['def', 'end', 'class', 'module', 'if', 'elsif', 'else', 'unless', 'while', 'until', 'for',
    'in', 'do', 'begin', 'rescue', 'ensure', 'return', 'yield', 'self', 'nil', 'true', 'false', 'and', 'or',
    'not', 'require', 'include', 'extend', 'attr_accessor', 'attr_reader', 'attr_writer']),
  { type: 'property', re: /:[A-Za-z_]\w*/y },
  { type: 'variable', re: /@@?[A-Za-z_]\w*/y },
  { type: 'number', re: /\b\d+(?:\.\d+)?\b/y },
  { type: 'function', re: /\b[A-Za-z_]\w*[!?]?(?=\s*\()/y },
  { type: 'operator', re: /[=+\-*/%<>!&|^~]+/y },
  { type: 'punctuation', re: /[{}[\]().,:;]/y },
]

const sqlRules: Rule[] = [
  { type: 'comment', re: /--[^\n]*|\/\*[\s\S]*?\*\//y },
  { type: 'string', re: /'(?:''|[^'\n])*'/y },
  words('keyword', ['select', 'from', 'where', 'insert', 'into', 'values', 'update', 'set', 'delete', 'create',
    'table', 'alter', 'drop', 'join', 'left', 'right', 'inner', 'outer', 'on', 'as', 'and', 'or', 'not', 'null',
    'is', 'in', 'like', 'order', 'by', 'group', 'having', 'limit', 'offset', 'union', 'distinct', 'case', 'when',
    'then', 'else', 'end'], 'i'),
  { type: 'number', re: /\b\d+(?:\.\d+)?\b/y },
  { type: 'operator', re: /[=<>!+\-*/%|]+/y },
  { type: 'punctuation', re: /[{}[\]().,:;]/y },
]

const iniRules: Rule[] = [
  { type: 'comment', re: /[;#][^\n]*/y },
  { type: 'keyword', re: /\[[^\]\n]+\]/y },
  { type: 'property', re: /[A-Za-z_][\w.-]*(?=\s*=)/y },
  { type: 'string', re: /"[^"]*"|'[^']*'/y },
  { type: 'number', re: /-?\b\d+(?:\.\d+)?\b/y },
  { type: 'punctuation', re: /[=:,.]/y },
]

function rulesFor(language: Language): Rule[] {
  switch (language) {
    case 'python': return pythonRules
    case 'json': return jsonRules
    case 'yaml': return yamlRules
    case 'toml': return tomlRules
    case 'shell': return shellRules
    case 'javascript':
    case 'typescript': return javascriptRules
    case 'html': return htmlRules
    case 'css': return cssRules
    case 'docker': return dockerRules
    case 'markdown': return markdownRules
    case 'clike': return clikeRules
    case 'ruby': return rubyRules
    case 'sql': return sqlRules
    case 'ini': return iniRules
    default: return []
  }
}

export function languageForPath(path: string): Language {
  const name = path.split('/').pop()?.toLowerCase() ?? ''
  const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1) : ''
  if (name === 'dockerfile' || name.startsWith('dockerfile.')) return 'docker'
  if (name === 'makefile') return 'shell'
  switch (ext) {
    case 'py': return 'python'
    case 'json':
    case 'jsonc': return 'json'
    case 'yml':
    case 'yaml': return 'yaml'
    case 'toml': return 'toml'
    case 'sh':
    case 'bash':
    case 'zsh':
    case 'fish': return 'shell'
    case 'js':
    case 'mjs':
    case 'cjs':
    case 'jsx': return 'javascript'
    case 'ts':
    case 'tsx':
    case 'mts':
    case 'cts': return 'typescript'
    case 'html':
    case 'htm':
    case 'xml':
    case 'svg': return 'html'
    case 'css':
    case 'scss':
    case 'sass':
    case 'less': return 'css'
    case 'md':
    case 'markdown':
    case 'mdx': return 'markdown'
    case 'go':
    case 'rs':
    case 'java':
    case 'c':
    case 'h':
    case 'cc':
    case 'cpp':
    case 'cxx':
    case 'hpp':
    case 'cs':
    case 'kt':
    case 'kts':
    case 'swift':
    case 'php': return 'clike'
    case 'rb': return 'ruby'
    case 'sql': return 'sql'
    case 'ini':
    case 'cfg':
    case 'conf':
    case 'properties': return 'ini'
    default: return 'plain'
  }
}

function tokenize(text: string, language: Language): Token[] {
  if (!text || text.length > MAX_HIGHLIGHT) return [{ type: 'plain', text }]
  const rules = rulesFor(language)
  if (!rules.length) return [{ type: 'plain', text }]
  const tokens: Token[] = []
  let position = 0
  let plainStart = 0
  while (position < text.length) {
    let matched = false
    for (const rule of rules) {
      rule.re.lastIndex = position
      const match = rule.re.exec(text)
      if (!match || match.index !== position || !match[0]) continue
      if (position > plainStart) tokens.push({ type: 'plain', text: text.slice(plainStart, position) })
      tokens.push({ type: rule.type, text: match[0] })
      position += match[0].length
      plainStart = position
      matched = true
      break
    }
    if (!matched) position += 1
  }
  if (plainStart < text.length) tokens.push({ type: 'plain', text: text.slice(plainStart) })
  return tokens
}

/** Tokens may span newlines (block comments, docstrings), so split them per line. */
function splitLines(tokens: readonly Token[]): Token[][] {
  const lines: Token[][] = [[]]
  for (const token of tokens) {
    let start = 0
    while (start < token.text.length) {
      const newline = token.text.indexOf('\n', start)
      if (newline < 0) {
        lines[lines.length - 1].push({ type: token.type, text: token.text.slice(start) })
        break
      }
      if (newline > start) {
        lines[lines.length - 1].push({ type: token.type, text: token.text.slice(start, newline) })
      }
      lines.push([])
      start = newline + 1
    }
  }
  return lines
}

export default function BenchCodeView({ text, path }: { text: string; path: string }) {
  const language = languageForPath(path)
  const lines = useMemo(() => splitLines(tokenize(text, language)), [text, language])
  const gutterWidth = `${Math.max(2, String(lines.length).length) + 1}ch`
  return <div className="bench-code-view" data-language={language}>
    <div className="bench-code-gutter" aria-hidden="true" style={{ minWidth: gutterWidth }}>
      {lines.map((_, index) => <span key={index}>{index + 1}</span>)}
    </div>
    <pre className="bench-code-pre" aria-label={`${path} 代码`}>
      {lines.map((line, index) => <div className="bench-code-line" key={index}>
        {line.length
          ? line.map((token, tokenIndex) =>
            <span key={tokenIndex} className={`bench-code-token is-${token.type}`}>{token.text}</span>)
          : '\u200b'}
      </div>)}
    </pre>
  </div>
}
