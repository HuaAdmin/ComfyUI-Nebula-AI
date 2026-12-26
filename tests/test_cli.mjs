import assert from 'node:assert/strict'
import { mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

import {
  DEFAULT_BASE_URL,
  PLUGIN_FOLDER_NAME,
  installPluginToCustomNodes,
  parseCliArgs,
  resolveCustomNodesDirFromInput,
} from '../bin/cli.mjs'

test('parseCliArgs parses install, update, doctor, uninstall and flags', () => {
  const ins = parseCliArgs([
    'install',
    '--comfyui-dir',
    'D:\\ComfyUI',
    '--api-key',
    'nb_sk_live_abc',
    '--base-url=https://ainebula.cc/',
    '--no-verify',
  ])
  assert.equal(ins.command, 'install')
  assert.equal(ins.comfyuiDir, 'D:\\ComfyUI')
  assert.equal(ins.apiKey, 'nb_sk_live_abc')
  assert.equal(ins.baseUrl, 'https://ainebula.cc')
  assert.equal(ins.noVerify, true)

  const doc = parseCliArgs(['doctor', '-k', 'nb_sk_live_xyz'])
  assert.equal(doc.command, 'doctor')
  assert.equal(doc.apiKey, 'nb_sk_live_xyz')

  assert.throws(() => parseCliArgs(['unknowncmd']))
})

test('resolveCustomNodesDirFromInput handles portable root, ComfyUI root, and custom_nodes directly', async () => {
  const base = await mkdtemp(join(tmpdir(), 'comfy-detect-'))
  try {
    const portableRoot = join(base, 'ComfyUI_windows_portable')
    const cnDir = join(portableRoot, 'ComfyUI', 'custom_nodes')
    await mkdir(cnDir, { recursive: true })

    assert.equal(resolveCustomNodesDirFromInput(portableRoot), cnDir)
    assert.equal(resolveCustomNodesDirFromInput(join(portableRoot, 'ComfyUI')), cnDir)
    assert.equal(resolveCustomNodesDirFromInput(cnDir), cnDir)
  } finally {
    await rm(base, { recursive: true, force: true })
  }
})

test('installPluginToCustomNodes copies plugin files, writes config.json, and preserves existing key on update', async () => {
  const base = await mkdtemp(join(tmpdir(), 'comfy-install-'))
  try {
    const customNodesDir = join(base, 'custom_nodes')
    await mkdir(customNodesDir, { recursive: true })

    // First install with API key
    const res1 = await installPluginToCustomNodes({
      customNodesDir,
      apiKey: 'nb_sk_live_initial_secret_1234',
      baseUrl: DEFAULT_BASE_URL,
    })
    assert.equal(res1.dryRun, false)
    assert.ok(existsSync(join(customNodesDir, PLUGIN_FOLDER_NAME, '__init__.py')))
    assert.ok(existsSync(join(customNodesDir, PLUGIN_FOLDER_NAME, 'web', 'nebula_ai.js')))
    assert.ok(existsSync(join(customNodesDir, PLUGIN_FOLDER_NAME, 'locales', 'zh', 'nodeDefs.json')))
    assert.ok(existsSync(join(customNodesDir, PLUGIN_FOLDER_NAME, 'example_workflows', '01_Text2Image_Basic.json')))

    const cfg1 = JSON.parse(await readFile(res1.configPath, 'utf8'))
    assert.equal(cfg1.api_key, 'nb_sk_live_initial_secret_1234')
    assert.equal(cfg1.base_url, 'https://ainebula.cc')

    // Update without passing --api-key must preserve existing key!
    const res2 = await installPluginToCustomNodes({
      customNodesDir,
      apiKey: '',
    })
    assert.equal(res2.preservedExistingKey, true)
    const cfg2 = JSON.parse(await readFile(res2.configPath, 'utf8'))
    assert.equal(cfg2.api_key, 'nb_sk_live_initial_secret_1234')
  } finally {
    await rm(base, { recursive: true, force: true })
  }
})
