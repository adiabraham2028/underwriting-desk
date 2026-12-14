'use strict'
const { app, BrowserWindow, session, dialog, Menu } = require('electron')
const { spawn } = require('node:child_process')
const { randomBytes } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const readline = require('node:readline')

app.setName('Underwriting Desk')
app.disableHardwareAcceleration()
app.commandLine.appendSwitch('disable-background-networking')
app.commandLine.appendSwitch('disable-component-update')
app.commandLine.appendSwitch('disable-sync')
app.commandLine.appendSwitch('disable-features', 'MediaRouter,OptimizationHints')
app.commandLine.appendSwitch('no-proxy-server')
const windows = process.platform === 'win32'
const root = path.join(process.resourcesPath, 'offline')
const profile = path.join(windows ? process.env.LOCALAPPDATA : app.getPath('appData'), app.getName())
fs.mkdirSync(profile, { recursive:true, mode:0o700 })
app.setPath('userData', profile)
const token = randomBytes(32).toString('hex')
let worker, ui, closing = false, failed = false
let startupTimer

function fail(message) {
  if (failed || closing) return
  failed = true
  dialog.showErrorBox('Underwriting Desk', message + '\n\nYour data folder is ' + path.join(profile, 'Data'))
  app.quit()
}

async function openWorkspace(port) {
  const origin = 'http://127.0.0.1:' + port
  const isolated = session.fromPartition('desk-ephemeral', { cache: false })
  const allowed = url => url.startsWith(origin + '/') || url.startsWith('blob:' + origin + '/')
  isolated.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  isolated.setPermissionCheckHandler(() => false)
  isolated.webRequest.onBeforeRequest((details, done) => {
    done({ cancel: !allowed(details.url) && !details.url.startsWith('data:') })
  })
  isolated.webRequest.onBeforeSendHeaders((details, done) => {
    if (details.url.startsWith(origin + '/')) details.requestHeaders['X-DESK-Instance'] = token
    done({ requestHeaders: details.requestHeaders })
  })
  isolated.on('will-download', (event, item) => {
    if (!allowed(item.getURL())) { event.preventDefault(); return }
    item.setSaveDialogOptions({defaultPath: path.join(app.getPath('downloads'), path.basename(item.getFilename()))})
    item.once('done', (_event, state) => {
      if (state === 'interrupted') dialog.showErrorBox('Download interrupted', 'Please choose a writable folder and try again.')
    })
  })
  ui.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  ui.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(origin + '/')) event.preventDefault()
  })
  ui.webContents.on('render-process-gone', () => fail('The workspace stopped unexpectedly. Reopen the app to continue.'))
  // Uvicorn starts accepting connections just after the lifespan callback.
  for (let attempt = 0; attempt < 40; attempt++) {
    try {
      const reply = await fetch(origin + '/api/desktop/session', {headers: {'X-DESK-Instance': token}})
      if (reply.ok) break
    } catch {}
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  await ui.loadURL(origin + '/')
  clearTimeout(startupTimer)
}

async function start() {
  fs.mkdirSync(profile, { recursive: true, mode: 0o700 })
  const menu = [
    ...(windows ? [] : [{ role: 'appMenu' }]),
    { role:'editMenu' },
    { label: 'View', submenu: [{role:'reload'}, {role:'resetZoom'}, {role:'zoomIn'}, {role:'zoomOut'}, {role:'togglefullscreen'}] },
    { role: 'windowMenu' }
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(menu))
  ui = new BrowserWindow({
    title: app.getName(), width:1330, height:860, minWidth:960, minHeight:620,
    backgroundColor:'#f6f8f9', autoHideMenuBar:true,
    ...(windows ? { icon: path.join(__dirname, 'icon.png') } : {}),
    webPreferences: { partition:'desk-ephemeral', sandbox:true, nodeIntegration:false,
                      contextIsolation:true, devTools:false, spellcheck:false, webSecurity:true }
  })
  ui.on('page-title-updated', event => event.preventDefault())
  await ui.loadFile(path.join(__dirname, 'opening.html'))
  // An explicit launcher from a trusted checkout can run a newer UI and
  // worker. Never discover code by following files in the user's documents.
  let code = root
  if (process.env.UNDERWRITING_CODE_ROOT) {
    const checkout = fs.realpathSync(process.env.UNDERWRITING_CODE_ROOT)
    const manifest = JSON.parse(fs.readFileSync(path.join(checkout, 'edition.json'), 'utf8'))
    if (manifest.product !== app.getName() || manifest.runtime !== 2 ||
        !fs.existsSync(path.join(checkout, 'backend', 'desktop_app.py')) ||
        !fs.existsSync(path.join(checkout, 'ui', 'index.html'))) {
      throw Error('This update does not match the installed edition or runtime. Get the latest full package.')
    }
    code = checkout
  }
  const runtime = path.join(root, 'python')
  const python = windows ? path.join(runtime, 'python.exe') : path.join(runtime, 'bin', 'python3.12')
  const env = {}
  for (const name of ['HOME','TMPDIR','TMP','TEMP','WINDIR','SystemRoot','SYSTEMROOT','USERPROFILE','APPDATA','LOCALAPPDATA','LANG','PATH']) {
    if (process.env[name]) env[name] = process.env[name]
  }
  Object.assign(env, {
    DESK_TESSDATA: path.join(root, 'tessdata'),
    DESK_MODEL_PATH: fs.existsSync(path.join(root, 'model.gguf')) ? path.join(root, 'model.gguf')
      : path.join(profile, 'Models', 'qwen35.gguf'),
    DESK_LLAMA_SERVER: path.join(root, 'inference', windows ? 'llama-server.exe' : 'llama-server'),
    OMP_THREAD_LIMIT: '2'
  })
  if (code !== root) env.UNDERWRITING_INSTALLED_RULES = path.join(root, 'backend', 'services', 'seed_classifications.py')
  if (!fs.existsSync(env.DESK_MODEL_PATH)) {
    fail('The local model is missing. Run the model setup included with the ZIP before opening the app.')
    return
  }
  worker = spawn(python, ['-I','-B','-X','utf8', path.join(code,'backend','desktop_app.py'),
    '--profile', path.join(profile, 'Data'), '--assets', path.join(code, 'ui')],
    { cwd: code, windowsHide:true, env, stdio:['pipe','pipe','pipe'] })
  worker.on('error', () => fail('Cannot start the local engine. Extract the entire package before opening it.'))
  worker.stdin.on('error', () => {})
  worker.stdin.write(token + '\n')
  worker.stderr.resume()
  const lines = readline.createInterface({ input: worker.stdout })
  lines.on('line', line => {
    const m = /^DESK_READY (\d+)$/.exec(line)
    if (m) openWorkspace(m[1]).catch(() => fail('Workspace files could not be loaded. Reinstall the complete package.'))
  })
  worker.once('exit', () => {
    if (closing) app.quit()
    else fail('The local engine stopped. Check free disk space, extract the complete package and reopen.')
  })
  startupTimer = setTimeout(() => fail('The local workspace took too long to open.'), 90000)
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', () => { if (ui && !ui.isDestroyed()) { ui.restore(); ui.focus() } })
  app.whenReady().then(start).catch(err => fail(err.message))
  app.on('window-all-closed', () => app.quit())
  app.on('before-quit', event => {
    if (closing) return
    closing = true
    clearTimeout(startupTimer)
    if (worker && worker.pid && worker.exitCode === null && !worker.signalCode) {
      event.preventDefault()
      worker.stdin.end()
      setTimeout(() => { if (worker.exitCode === null) worker.kill(); app.quit() }, 16000).unref()
    }
  })
}
