import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import ts from 'typescript'

const sourceRoot = fileURLToPath(new URL('../src/', import.meta.url))

function sourceFiles(directory) {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap(entry => {
    const filename = path.join(directory, entry.name)
    if (entry.isSymbolicLink()) return []
    if (entry.isDirectory()) return sourceFiles(filename)
    return /\.(ts|tsx|vue|css)$/.test(entry.name) ? [filename] : []
  })
}

function imports(filename, source) {
  if (filename.endsWith('.css')) {
    return [...source.matchAll(/@import\s+['"]([^'"]+)['"]/g)].map(match => match[1])
  }
  const script = filename.endsWith('.vue')
    ? [...source.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)].map(match => match[1]).join('\n')
    : source
  const tree = ts.createSourceFile(filename, script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const result = []
  function visit(node) {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier
        && ts.isStringLiteral(node.moduleSpecifier)) result.push(node.moduleSpecifier.text)
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword
        && node.arguments[0] && ts.isStringLiteral(node.arguments[0])) result.push(node.arguments[0].text)
    ts.forEachChild(node, visit)
  }
  visit(tree)
  return result
}

test('shared UI and features do not import concrete standard or plugin pages', () => {
  const violations = []
  for (const directory of ['components', 'features', 'utils']) {
    for (const filename of sourceFiles(path.join(sourceRoot, directory))) {
      for (const specifier of imports(filename, fs.readFileSync(filename, 'utf8'))) {
        const target = specifier.startsWith('@/') ? path.resolve(sourceRoot, specifier.slice(2))
          : specifier.startsWith('.') ? path.resolve(path.dirname(filename), specifier) : null
        if (!target) continue
        const relative = path.relative(sourceRoot, target).replaceAll('\\', '/')
        if (relative.startsWith('standard/') || relative.startsWith('plugins/modules/')) {
          violations.push(`${path.relative(sourceRoot, filename)} -> ${specifier}`)
        }
      }
    }
  }
  assert.deepEqual(violations, [], 'Move shared capability to its feature owner; pages assemble it.')
})

test('all local source imports resolve after domain moves', () => {
  const missing = []
  for (const filename of sourceFiles(sourceRoot)) {
    for (const specifier of imports(filename, fs.readFileSync(filename, 'utf8'))) {
      const clean = specifier.split('?')[0]
      const target = clean.startsWith('@/') ? path.resolve(sourceRoot, clean.slice(2))
        : clean.startsWith('.') ? path.resolve(path.dirname(filename), clean) : null
      if (!target) continue
      const candidates = ['', '.ts', '.tsx', '.vue', '.js', '.mjs', '.css', '.json', '/index.ts', '/index.js']
      if (!candidates.some(suffix => fs.existsSync(target + suffix))) {
        missing.push(`${path.relative(sourceRoot, filename)} -> ${specifier}`)
      }
    }
  }
  assert.deepEqual(missing, [], 'Move source consumers, independent entries and shared data references together.')
})
