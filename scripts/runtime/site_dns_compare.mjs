import { execFileSync } from 'node:child_process'
import { getServers, Resolver } from 'node:dns/promises'
import { performance } from 'node:perf_hooks'

// Ask for the same public name on both paths while Windows getaddrinfo is still waiting.
const host = process.argv[2]

function configuredServers() {
  if (process.platform !== 'win32') return getServers()
  // On MF, Node reports only 127.0.0.1 while Windows uses the LAN gateway over IPv4 and IPv6.
  const command = `$adapters = [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()
foreach ($adapter in $adapters) {
  if ($adapter.OperationalStatus -ne 'Up') { continue }
  $properties = $adapter.GetIPProperties()
  if ($properties.GatewayAddresses.Count) {
    foreach ($address in $properties.DnsAddresses) { $address.ToString() }
  }
}`
  const output = execFileSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', command], {
    windowsHide: true, timeout: 2000, encoding: 'utf8',
  })
  return [...new Set(output.trim().split(/\s+/).filter(Boolean))]
}

async function query(resolver, type) {
  const start = performance.now()
  let result
  try {
    const answers = await resolver.resolve(host, type)
    result = { addresses: answers.length }
  } catch (error) {
    result = error.code === 'ENODATA' ? { addresses: 0 } : { error: error.code ?? error.name }
  }
  return { ...result, ms: Math.round(performance.now() - start) }
}

async function measure(server) {
  const resolver = new Resolver({ timeout: 2000, tries: 1 })
  resolver.setServers([server])
  const [ipv4, ipv6] = await Promise.all([query(resolver, 'A'), query(resolver, 'AAAA')])
  return { server, ipv4, ipv6 }
}

const [local, reference] = await Promise.all([Promise.all(configuredServers().map(measure)), measure('119.29.29.29')])
console.log(JSON.stringify({ configured: local, dnspod: reference }))
