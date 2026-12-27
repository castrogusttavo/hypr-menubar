// Turns the icons named in bar-icons.json into the "Busca Icons" font the bar draws with.
// The default set is Hugeicons Free. With a Pro license, install a Pro package and name it:
//   ICONS=@hugeicons-pro/core-solid-rounded npm run icons
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { homedir, tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const set = process.env.ICONS ?? '@hugeicons/core-free-icons'
const attr = (key) => key.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)
const here = (name) => fileURLToPath(new URL(name, import.meta.url))

const svgs = mkdtempSync(join(tmpdir(), 'bar-icons-'))
for (const [name, source] of Object.entries(JSON.parse(readFileSync(here('bar-icons.json'))))) {
  const { default: nodes } = await import(`${set}/${source}Icon`)
  const body = nodes
    .map(([tag, { key, ...props }]) => `<${tag} ${Object.entries(props).map(([k, v]) => `${attr(k)}="${v}"`).join(' ')}/>`)
    .join('')
  writeFileSync(join(svgs, `${name}.svg`), `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">${body}</svg>`)
}

const venv = join(homedir(), '.local/share/hypr-menubar/venv')
const python = join(venv, 'bin/python')
if (!existsSync(python)) {
  mkdirSync(venv, { recursive: true })
  execFileSync('python3', ['-m', 'venv', venv], { stdio: 'inherit' })
  execFileSync(python, ['-m', 'pip', 'install', '--quiet', 'fonttools', 'skia-pathops'], { stdio: 'inherit' })
}
execFileSync(python, [here('icon-font.py'), svgs, process.argv[2] ?? here('../fonts/busca-icons.ttf')], { stdio: 'inherit' })
