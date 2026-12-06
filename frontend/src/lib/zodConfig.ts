/**
 * Zod would otherwise probe `new Function` for faster parsing. The production CSP has no
 * 'unsafe-eval', so the probe is blocked and reported as a violation. Imported first in
 * main.tsx so it runs before any module builds a schema.
 */
import { z } from 'zod'

z.config({ jitless: true })
