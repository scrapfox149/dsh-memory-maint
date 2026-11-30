// 打包前清理 __pycache__ / *.pyc（2026-11-30）
// 为什么需要：package.json 的 files 是白名单，列了 modules/ 和 py-core/ 两个目录，
// 目录里的 __pycache__ 会被一起收进 tgz（0.5.1 实测 10 个 .pyc、约 150 KB）。
// .npmignore 在 files 白名单下不生效，所以用 prepack 钩子先删掉。
import { readdirSync, rmSync, statSync } from 'node:fs'
import { join } from 'node:path'

let removed = 0
function walk(dir) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (!e.isDirectory()) continue
    const p = join(dir, e.name)
    if (e.name === '__pycache__') {
      rmSync(p, { recursive: true, force: true })
      removed += 1
      continue
    }
    walk(p)
  }
}
walk(process.cwd())
console.log('clean-pycache: 删掉 %d 个 __pycache__', removed)
