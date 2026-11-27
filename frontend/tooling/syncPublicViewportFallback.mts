import { writePublicViewportFallback } from './publicViewportFallback.ts'

const output = process.argv[2]
if (!output) throw new Error('Pass the frontend output directory')
await writePublicViewportFallback(output)
