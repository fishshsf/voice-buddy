const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  ipcMain,
  shell,
  nativeImage,
  globalShortcut,
} = require('electron')
const { spawn } = require('node:child_process')
const { randomBytes } = require('node:crypto')
const path = require('node:path')
const fs = require('node:fs')
const { createInterface } = require('node:readline')
const root = path.join(__dirname, '..')
const logs = path.join(process.env.LOCALAPPDATA, 'XiaoPeng', 'logs')
const token = randomBytes(32).toString('hex')
const hidden = process.argv.includes('--hidden')
const iconPath = path.join(
  root,
  ...(app.isPackaged ? [] : ['..']),
  'assets',
  'icon.ico',
)
let win,
  tray,
  shutting = false,
  backend,
  port,
  lastPending,
  lastListen,
  lastStatus
let restartCount = 0
let startup

function openWindow() {
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
}

function service() {
  const frozen = app.isPackaged
  const exe = frozen
    ? path.join(process.resourcesPath, 'backend', 'backend.exe')
    : path.join(root, '..', '.venv', 'Scripts', 'python.exe')
  const args = frozen ? [] : ['-X', 'utf8', path.join(root, '..', 'main.py')]
  const child = spawn(exe, args, {
    windowsHide: true,
    cwd: frozen ? process.resourcesPath : path.dirname(root),
    env: { ...process.env, BUDDY_TOKEN: token, PYTHONUTF8: '1' },
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  backend = child
  child.stderr.resume()
  createInterface({ input: child.stdout }).on('line', (line) => {
    if (/^PORT=\d+$/.test(line)) port = Number(line.slice(5))
  })
  child.on('error', () => {
    port = undefined
  })
  child.on('close', () => {
    if (backend !== child) return
    port = undefined
    if (!shutting && ++restartCount <= 3) setTimeout(service, 1200)
  })
}

async function call(route, body) {
  if (!port) throw new Error('启动中')
  const response = await fetch('http://127.0.0.1:' + port + '/' + route, {
    method: body ? 'POST' : 'GET',
    body: body ? JSON.stringify(body) : undefined,
    headers: {
      'Content-Type': 'application/json',
      Authorization: 'Bearer ' + token,
    },
    redirect: 'error',
    signal: AbortSignal.timeout(3800),
  })
  if (!response.ok)
    throw new Error(
      response.status === 409 ? '当前任务尚未结束' : '请检查输入或密钥格式',
    )
  const state = await response.json()
  if (route === 'state') {
    restartCount = 0
    if (lastListen !== state.listen || lastStatus !== state.mic) {
      lastListen = state.listen
      lastStatus = state.mic
      trayMenu()
    }
    if (state.pending && lastPending !== state.pending.id) {
      lastPending = state.pending.id
      if (state.pending.confirm || !state.speak || !state.listen) openWindow()
    }
    state.startup = startup ??= app.getLoginItemSettings({
      path: process.execPath,
      args: ['--hidden'],
    }).openAtLogin
  }
  return state
}

function trayMenu() {
  tray.setToolTip(
    lastStatus === 'ready'
      ? '小鹏 · 等待唤醒'
      : lastListen
        ? '小鹏 · 检查麦克风'
        : '小鹏 · 监听已关闭',
  )
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: '打开小鹏', click: openWindow },
      {
        label: '唤醒词监听',
        type: 'checkbox',
        checked: !!lastListen,
        click: () =>
          call('settings', { listen: !lastListen }).catch(openWindow),
      },
      {
        label: '停止当前任务',
        click: () => call('cancel', {}).catch(() => {}),
      },
      { type: 'separator' },
      { label: '退出小鹏', click: () => app.quit() },
    ]),
  )
}

function main() {
  app.setAppUserModelId('local.buddy.xiaopeng')
  Menu.setApplicationMenu(null)
  service()
  win = new BrowserWindow({
    width: 448,
    height: 650,
    minWidth: 416,
    minHeight: 600,
    maxWidth: 620,
    show: false,
    frame: false,
    resizable: true,
    backgroundColor: '#f7fbfc',
    icon: iconPath,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false,
      devTools: !app.isPackaged,
    },
  })
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-navigate', (e) => e.preventDefault())
  win.webContents.session.setPermissionRequestHandler(
    (_contents, _permission, callback) => callback(false),
  )
  win.once('ready-to-show', () => {
    if (!hidden) openWindow()
  })
  win.on('close', (e) => {
    if (!shutting) {
      e.preventDefault()
      win.hide()
    }
  })
  tray = new Tray(nativeImage.createFromPath(iconPath))
  tray.on('click', openWindow)
  trayMenu()
  ipcMain.handle('buddy', async (event, route, data) => {
    if (
      event.sender !== win.webContents ||
      event.senderFrame !== win.webContents.mainFrame
    )
      throw new Error('无效来源')
    if (route === 'minimize') return win.minimize()
    if (route === 'hide') return win.hide()
    if (route === 'logs') {
      fs.mkdirSync(logs, { recursive: true })
      return shell.openPath(logs)
    }
    if (route === 'startup') {
      const options = { path: process.execPath, args: ['--hidden'] }
      app.setLoginItemSettings({ ...options, openAtLogin: !!data })
      startup = app.getLoginItemSettings(options).openAtLogin
      return startup
    }
    if (route === 'retry' && !port && backend?.exitCode !== null) {
      restartCount = 0
      service()
      return
    }
    if (['state', 'settings', 'submit', 'cancel', 'clear'].includes(route))
      return call(route, route === 'state' ? undefined : data || {})
  })
  globalShortcut.register('Control+Alt+Escape', () =>
    call('cancel', {}).catch(() => {}),
  )
  win.loadFile(path.join(root, 'build', 'ui', 'index.html'))
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    if (win) openWindow()
  })
  app.on('before-quit', () => {
    shutting = true
    globalShortcut.unregisterAll()
    if (backend) backend.stdin.end()
    tray?.destroy()
  })
  app.whenReady().then(main)
}
