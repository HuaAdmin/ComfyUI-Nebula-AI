#!/usr/bin/env node
/**
 * comfyui-nebula-ai — Cross-platform one-click installer, updater & doctor CLI
 * for the ComfyUI-Nebula-AI custom node suite.
 *
 * Zero external npm dependencies (Node.js >= 18.17).
 */

import { cp, mkdir, readFile, rm, stat, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { createInterface } from 'node:readline/promises'
import { fileURLToPath } from 'node:url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = dirname(__filename)
export const PACKAGE_ROOT = resolve(__dirname, '..')
export const PLUGIN_FOLDER_NAME = 'ComfyUI-Nebula-AI'
export const DEFAULT_BASE_URL = 'https://ainebula.cc'

const PLUGIN_COPY_ITEMS = [
  '__init__.py',
  'requirements.txt',
  'pyproject.toml',
  'LICENSE',
  'README.md',
  'README_EN.md',
  'nebula_nodes',
  'web',
  'locales',
  'example_workflows',
  'docs',
]

export function parseCliArgs(argv) {
  const opts = {
    command: 'help',
    comfyuiDir: '',
    customNodesDir: '',
    apiKey: '',
    baseUrl: '',
    timeoutSec: null,
    noVerify: false,
    dryRun: false,
    yes: false,
  }
  const args = [...argv]
  if (args.length > 0 && !args[0].startsWith('-')) {
    const cmd = args.shift().toLowerCase()
    if (['install', 'setup', 'init', 'add'].includes(cmd)) {
      opts.command = 'install'
    } else if (['update', 'upgrade'].includes(cmd)) {
      opts.command = 'update'
    } else if (['doctor', 'check', 'test', 'verify'].includes(cmd)) {
      opts.command = 'doctor'
    } else if (['uninstall', 'remove'].includes(cmd)) {
      opts.command = 'uninstall'
    } else if (cmd === 'version') {
      opts.command = 'version'
    } else if (cmd === 'help') {
      opts.command = 'help'
    } else {
      throw new Error(`未知子命令: ${cmd}。可用命令：install / update / doctor / uninstall / --help`)
    }
  } else if (args.length === 0) {
    opts.command = 'help'
  }

  for (let i = 0; i < args.length; i++) {
    const raw = args[i]
    if (raw === '-h' || raw === '--help') {
      opts.command = 'help'
      continue
    }
    if (raw === '-v' || raw === '--version') {
      opts.command = 'version'
      continue
    }
    if (raw === '--no-verify' || raw === '--skip-verify') {
      opts.noVerify = true
      continue
    }
    if (raw === '--dry-run') {
      opts.dryRun = true
      continue
    }
    if (raw === '-y' || raw === '--yes') {
      opts.yes = true
      continue
    }

    let flag = raw
    let value
    const eqIdx = raw.indexOf('=')
    if (eqIdx > 0) {
      flag = raw.slice(0, eqIdx)
      value = raw.slice(eqIdx + 1)
    }
    const nextVal = () => {
      if (value !== undefined) return value
      const next = args[++i]
      if (next === undefined || next.startsWith('-')) {
        throw new Error(`参数 ${flag} 缺少取值`)
      }
      return next
    }

    switch (flag) {
      case '--comfyui-dir':
      case '--dir':
      case '-d':
        opts.comfyuiDir = nextVal().trim()
        break
      case '--custom-nodes-dir':
        opts.customNodesDir = nextVal().trim()
        break
      case '--api-key':
      case '--key':
      case '-k':
        opts.apiKey = nextVal().trim()
        break
      case '--base-url':
      case '--url':
      case '-u':
        opts.baseUrl = nextVal().trim().replace(/\/+$/, '')
        break
      case '--timeout':
        opts.timeoutSec = Number(nextVal())
        break
      default:
        throw new Error(`无法识别的参数: ${raw}。运行 --help 查看帮助。`)
    }
  }
  return opts
}

/**
 * Given a user-supplied directory (either ComfyUI root, portable root, or custom_nodes directly),
 * resolve the exact custom_nodes directory path.
 */
export function resolveCustomNodesDirFromInput(inputPath) {
  const abs = resolve(inputPath)
  const lower = abs.toLowerCase()
  if (lower.endsWith('custom_nodes')) {
    return abs
  }
  if (existsSync(join(abs, 'custom_nodes'))) {
    return join(abs, 'custom_nodes')
  }
  // ComfyUI_windows_portable/ComfyUI/custom_nodes
  if (existsSync(join(abs, 'ComfyUI', 'custom_nodes'))) {
    return join(abs, 'ComfyUI', 'custom_nodes')
  }
  // If user passed an empty/new ComfyUI root directory that has main.py or comfy/
  if (existsSync(join(abs, 'main.py')) || existsSync(join(abs, 'comfy'))) {
    return join(abs, 'custom_nodes')
  }
  return join(abs, 'custom_nodes')
}

/**
 * Auto-detect common ComfyUI installation directories across Windows / macOS / Linux.
 */
export function detectComfyUICandidates(platform = process.platform, env = process.env, home = homedir()) {
  const rawCandidates = []
  if (env.COMFYUI_PATH) rawCandidates.push(env.COMFYUI_PATH)
  if (env.COMFYUI_DIR) rawCandidates.push(env.COMFYUI_DIR)

  if (platform === 'win32') {
    const localAppData = env.LOCALAPPDATA || join(home, 'AppData', 'Local')
    rawCandidates.push(
      join(home, 'Documents', 'ComfyUI'),
      join(home, 'Desktop', 'ComfyUI'),
      join(home, 'ComfyUI'),
      join(localAppData, 'Programs', '@comfyorgcomfyui-electron', 'resources', 'ComfyUI'),
      'C:\\ComfyUI',
      'C:\\ComfyUI_windows_portable\\ComfyUI',
      'D:\\ComfyUI',
      'D:\\ComfyUI_windows_portable\\ComfyUI',
      'D:\\ComfyUI-aki-v1.4',
      'D:\\ComfyUI-aki-v1.3',
      'E:\\ComfyUI',
      'E:\\ComfyUI_windows_portable\\ComfyUI'
    )
  } else if (platform === 'darwin') {
    rawCandidates.push(
      join(home, 'Documents', 'ComfyUI'),
      join(home, 'ComfyUI'),
      join(home, 'Applications', 'ComfyUI')
    )
  } else {
    rawCandidates.push(
      join(home, 'ComfyUI'),
      '/root/ComfyUI',
      '/root/autodl-tmp/ComfyUI',
      '/workspace/ComfyUI',
      '/opt/ComfyUI'
    )
  }

  const found = []
  const seen = new Set()
  for (const cand of rawCandidates) {
    if (!cand) continue
    const abs = resolve(cand)
    const cn = existsSync(join(abs, 'custom_nodes'))
      ? join(abs, 'custom_nodes')
      : existsSync(join(abs, 'ComfyUI', 'custom_nodes'))
        ? join(abs, 'ComfyUI', 'custom_nodes')
        : ''
    if (cn && !seen.has(cn.toLowerCase())) {
      seen.add(cn.toLowerCase())
      found.push(cn)
    }
  }
  return found
}

export async function verifyNebulaConnection(baseUrl, apiKey) {
  const cleanUrl = (baseUrl || DEFAULT_BASE_URL).replace(/\/+$/, '')
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 20_000)
  try {
    const resp = await fetch(`${cleanUrl}/api/open/v1/account`, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${apiKey}`,
        'User-Agent': 'comfyui-nebula-ai-cli/1.0.0',
      },
      signal: controller.signal,
    })
    const data = await resp.json().catch(() => ({}))
    if (!resp.ok) {
      const msg = data?.error?.message || data?.message || `HTTP ${resp.status}`
      return { ok: false, summary: msg }
    }
    const acc = data?.account || data
    const parts = ['API 连接与鉴权通过']
    if (acc?.nickname) parts.push(`账号: ${acc.nickname}`)
    if (acc?.points_balance !== undefined) parts.push(`可用积分: ${acc.points_balance}`)
    if (acc?.effective_concurrency !== undefined) parts.push(`并发上限: ${acc.effective_concurrency}`)
    return { ok: true, summary: parts.join(' · ') }
  } catch (err) {
    return { ok: false, summary: err instanceof Error ? err.message : String(err) }
  } finally {
    clearTimeout(timer)
  }
}

export async function installPluginToCustomNodes({
  customNodesDir,
  apiKey = '',
  baseUrl = '',
  timeoutSec = null,
  dryRun = false,
  sourceRoot = PACKAGE_ROOT,
}) {
  const targetDir = join(resolve(customNodesDir), PLUGIN_FOLDER_NAME)
  const configPath = join(targetDir, 'config.json')

  // Preserve existing config.json if already installed
  let existingCfg = {}
  if (existsSync(configPath)) {
    try {
      const parsed = JSON.parse(await readFile(configPath, 'utf8'))
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        existingCfg = parsed
      }
    } catch (_) {}
  }

  const nextCfg = { ...existingCfg }
  if (apiKey && !apiKey.includes('YOUR_API_KEY')) {
    nextCfg.api_key = apiKey
  }
  if (baseUrl) {
    nextCfg.base_url = baseUrl.replace(/\/+$/, '')
  } else if (!nextCfg.base_url) {
    nextCfg.base_url = DEFAULT_BASE_URL
  }
  if (typeof timeoutSec === 'number' && !Number.isNaN(timeoutSec) && timeoutSec >= 30) {
    nextCfg.timeout_sec = Math.min(1200, Math.round(timeoutSec))
  } else if (!nextCfg.timeout_sec) {
    nextCfg.timeout_sec = 300
  }
  if (nextCfg.auto_refresh_models === undefined) {
    nextCfg.auto_refresh_models = true
  }

  if (dryRun) {
    return {
      targetDir,
      configPath,
      configWritten: Object.keys(nextCfg).length > 0,
      dryRun: true,
    }
  }

  await mkdir(targetDir, { recursive: true })

  for (const item of PLUGIN_COPY_ITEMS) {
    const src = join(sourceRoot, item)
    if (!existsSync(src)) continue
    const dst = join(targetDir, item)
    const st = await stat(src)
    if (st.isDirectory()) {
      await rm(dst, { recursive: true, force: true })
      await cp(src, dst, {
        recursive: true,
        filter: (p) => !p.includes('__pycache__') && !p.endsWith('.pyc'),
      })
    } else {
      await cp(src, dst, { force: true })
    }
  }

  await writeFile(configPath, JSON.stringify(nextCfg, null, 2) + '\n', { encoding: 'utf8', mode: 0o600 })

  return {
    targetDir,
    configPath,
    configWritten: true,
    preservedExistingKey: Boolean(existingCfg.api_key && !apiKey),
    dryRun: false,
  }
}

async function resolveTargetCustomNodes(opts) {
  if (opts.customNodesDir) {
    return resolve(opts.customNodesDir)
  }
  if (opts.comfyuiDir) {
    return resolveCustomNodesDirFromInput(opts.comfyuiDir)
  }

  const detected = detectComfyUICandidates()
  if (detected.length === 1 && (opts.yes || !process.stdin.isTTY)) {
    return detected[0]
  }
  if (detected.length >= 1 && opts.yes) {
    return detected[0]
  }

  if (!process.stdin.isTTY) {
    if (detected.length > 0) return detected[0]
    throw new Error(
      '未能自动找到 ComfyUI 目录，请通过 --comfyui-dir "<你的ComfyUI路径>" 指定，例如：\n' +
        '  npx -y comfyui-nebula-ai@latest install --comfyui-dir "D:\\ComfyUI_windows_portable\\ComfyUI" --api-key "nb_sk_live_..."'
    )
  }

  const rl = createInterface({ input: process.stdin, output: process.stdout })
  try {
    if (detected.length > 0) {
      console.log('\n🔎 已自动检测到以下 ComfyUI 插件目录：')
      detected.forEach((p, idx) => console.log(`  [${idx + 1}] ${p}`))
      const ans = (await rl.question('\n直接回车选择 [1]，或粘贴你的 ComfyUI 安装目录路径：')).trim()
      if (!ans) return detected[0]
      const idx = Number(ans)
      if (Number.isInteger(idx) && idx >= 1 && idx <= detected.length) {
        return detected[idx - 1]
      }
      return resolveCustomNodesDirFromInput(ans)
    } else {
      console.log('\n未在默认位置找到 ComfyUI。请拖入或粘贴你的 ComfyUI 文件夹路径（例如 D:\\ComfyUI-aki-v1.4）：')
      const ans = (await rl.question('ComfyUI 路径: ')).trim().replace(/^["']|["']$/g, '')
      if (!ans) {
        throw new Error('已取消：未提供 ComfyUI 目录路径。')
      }
      return resolveCustomNodesDirFromInput(ans)
    }
  } finally {
    rl.close()
  }
}

async function readVersion() {
  try {
    const pkg = JSON.parse(await readFile(join(PACKAGE_ROOT, 'package.json'), 'utf8'))
    return pkg.version || '1.0.0'
  } catch {
    return '1.0.0'
  }
}

export function printHelp(version) {
  console.log(`ComfyUI-Nebula-AI 一键安装与管理工具 v${version}

用法：
  1) 一键安装插件并自动配置 API Key（小白最推荐）：
     npx -y comfyui-nebula-ai@latest install --api-key "nb_sk_live_你的密钥"

  2) 指定 ComfyUI 目录安装（适用于秋葉整合包 / 便携包 / 自定义磁盘）：
     npx -y comfyui-nebula-ai@latest install --comfyui-dir "D:\\ComfyUI_windows_portable\\ComfyUI" --api-key "nb_sk_live_你的密钥"

  3) 一键更新插件（自动保留你已配好的 API Key）：
     npx -y comfyui-nebula-ai@latest update [--comfyui-dir <目录>]

  4) 检查安装状态与 API 连通性 / 剩余积分：
     npx -y comfyui-nebula-ai@latest doctor [--api-key <密钥>] [--base-url <站点地址>]

  5) 卸载插件：
     npx -y comfyui-nebula-ai@latest uninstall [--comfyui-dir <目录>]

常用参数：
  -d, --comfyui-dir <path>      ComfyUI 根目录（或便携包目录）
  --custom-nodes-dir <path>     直接指定 custom_nodes 文件夹路径
  -k, --api-key <key>           Nebula API Key (nb_sk_live_...)
  -u, --base-url <url>          Nebula 站点地址（默认 ${DEFAULT_BASE_URL}）
  --timeout <sec>               任务等待超时秒数（默认 300）
  --no-verify                   跳过安装前的在线密钥验证
  --dry-run                     演练模式，仅打印操作不写入磁盘
  -y, --yes                     自动确认首个检测到的 ComfyUI 目录
  -v, --version                 显示版本号
  -h, --help                    显示此帮助信息
`)
}

export async function runMain(argv = process.argv.slice(2)) {
  const version = await readVersion()
  let opts
  try {
    opts = parseCliArgs(argv)
  } catch (err) {
    console.error(`✗ ${err.message}`)
    return 1
  }

  if (opts.command === 'help') {
    printHelp(version)
    return 0
  }
  if (opts.command === 'version') {
    console.log(version)
    return 0
  }

  const baseUrl = (opts.baseUrl || process.env.NEBULA_API_BASE || DEFAULT_BASE_URL).replace(/\/+$/, '')
  const apiKey = (opts.apiKey || process.env.NEBULA_API_KEY || '').trim()

  if (opts.command === 'doctor') {
    console.log(`🔎 Nebula AI Studio ComfyUI 插件自检 (v${version})\n`)
    const detected = opts.comfyuiDir
      ? [resolveCustomNodesDirFromInput(opts.comfyuiDir)]
      : detectComfyUICandidates()
    let keyToCheck = apiKey
    let urlToCheck = baseUrl

    if (detected.length > 0) {
      for (const cn of detected) {
        const pDir = join(cn, PLUGIN_FOLDER_NAME)
        const installed = existsSync(join(pDir, '__init__.py'))
        console.log(`• ComfyUI 目录: ${cn}`)
        console.log(`  插件状态: ${installed ? '✅ 已安装' : '⚪ 未安装'} (${pDir})`)
        const cfgFile = join(pDir, 'config.json')
        if (installed && existsSync(cfgFile)) {
          try {
            const cfg = JSON.parse(await readFile(cfgFile, 'utf8'))
            if (!keyToCheck && cfg.api_key) keyToCheck = cfg.api_key
            if (!opts.baseUrl && cfg.base_url) urlToCheck = cfg.base_url
            console.log(`  本地配置: ${cfg.api_key ? '✅ 已保存 API Key' : '⚠️ 尚未填写 API Key'} · 站点 ${cfg.base_url || DEFAULT_BASE_URL}`)
          } catch (_) {}
        }
      }
    } else {
      console.log('• 未自动检测到本地 ComfyUI 目录（可使用 --comfyui-dir 指定路径）。')
    }

    if (!keyToCheck) {
      console.log('\n⚠️ 未提供 API Key，跳过在线连通性测试（可附带 --api-key nb_sk_live_... 检测余额）。')
      return 0
    }
    console.log(`\n🌐 正在测试连接 ${urlToCheck} ...`)
    const res = await verifyNebulaConnection(urlToCheck, keyToCheck)
    if (!res.ok) {
      console.error(`✗ 连接检测失败：${res.summary}`)
      return 1
    }
    console.log(`✅ ${res.summary}`)
    return 0
  }

  let customNodesDir
  try {
    customNodesDir = await resolveTargetCustomNodes(opts)
  } catch (err) {
    console.error(`✗ ${err.message}`)
    return 1
  }

  if (opts.command === 'uninstall') {
    const targetDir = join(customNodesDir, PLUGIN_FOLDER_NAME)
    if (opts.dryRun) {
      console.log(`[dry-run] 将删除目录: ${targetDir}`)
      return 0
    }
    if (!existsSync(targetDir)) {
      console.log(`ℹ️ 未在 ${targetDir} 找到已安装的 ComfyUI-Nebula-AI 插件。`)
      return 0
    }
    await rm(targetDir, { recursive: true, force: true })
    console.log(`✅ 已卸载插件目录: ${targetDir}`)
    console.log('重启 ComfyUI 后生效。')
    return 0
  }

  // install / update
  if (apiKey && !apiKey.includes('YOUR_API_KEY') && !opts.noVerify) {
    console.log(`[1/2] 正在验证 Nebula API 密钥与站点连通性 (${baseUrl}) ...`)
    const check = await verifyNebulaConnection(baseUrl, apiKey)
    if (check.ok) {
      console.log(`  ✅ ${check.summary}`)
    } else {
      console.warn(`  ⚠️ 在线验证未通过：${check.summary}`)
      console.warn('     将继续安装插件（后续可随时在 ComfyUI 设置面板修改 API Key）。')
    }
  } else {
    console.log('[1/2] 准备安装 ComfyUI-Nebula-AI 插件文件...')
  }

  console.log(`[2/2] 正在写入插件到 ${join(customNodesDir, PLUGIN_FOLDER_NAME)} ...`)
  const result = await installPluginToCustomNodes({
    customNodesDir,
    apiKey,
    baseUrl: opts.baseUrl || '',
    timeoutSec: opts.timeoutSec,
    dryRun: opts.dryRun,
  })

  if (result.dryRun) {
    console.log(`[dry-run] 目标目录: ${result.targetDir}`)
    console.log(`[dry-run] 配置文件: ${result.configPath}`)
    return 0
  }

  console.log(`\n🎉 安装成功！`)
  console.log(`   插件目录: ${result.targetDir}`)
  if (apiKey && !apiKey.includes('YOUR_API_KEY')) {
    console.log(`   密钥配置: ✅ 已安全写入本地 config.json（无需在画布中重复填写）`)
  } else if (result.preservedExistingKey) {
    console.log(`   密钥配置: ✅ 已自动保留你原有的 API Key 配置`)
  } else {
    console.log(`   密钥配置: 请在重启 ComfyUI 后打开右上角「⚙️ 设置 → Nebula AI」填入 nb_sk_live_... 密钥`)
  }
  console.log('')
  console.log('👉 下一步（只需 2 步）：')
  console.log('   1. 完全关闭并重新启动 ComfyUI。')
  console.log('   2. 点击左上角「工作流 (Workflow) → 浏览模板 (Browse Templates) → ComfyUI-Nebula-AI」，')
  console.log('      任选一套现成模板点击「运行 (Queue)」即可开始生图/生视频！')
  return 0
}

// Run when executed directly as CLI
const isDirectRun = process.argv[1] && resolve(process.argv[1]) === resolve(__filename)
if (isDirectRun) {
  runMain().then((code) => process.exit(code))
}
