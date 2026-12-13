import { useState, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import {
  AudioLines,
  ArrowLeft,
  ArrowUp,
  Check,
  ChevronRight,
  Clock3,
  FileText,
  KeyRound,
  MessageCircleMore,
  Mic,
  MicOff,
  Minus,
  Music2,
  Plus,
  Settings2,
  Square,
  Wifi,
  X,
} from 'lucide-react'
import { Buddy } from './Buddy'
import './style.css'

type State = {
  model: string
  listen: boolean
  speak: boolean
  screenshots: boolean
  wake: string
  configured: boolean
  mic: string
  messages: { id: string; role: string; text: string }[]
  pending: null | { id: string; confirm: boolean; options: string[] }
  step: string
  busy: boolean
  awake: boolean
  speaking: boolean
  preference: string
  startup: boolean
}
declare global {
  interface Window {
    buddy: { call: (name: string, data?: unknown) => Promise<any> }
  }
}
const api = window.buddy.call
const shortcuts = [
  {
    icon: MessageCircleMore,
    title: '微信消息',
    prompt: '帮我用微信给',
    tone: 'green',
  },
  {
    icon: Music2,
    title: '播放音乐',
    prompt: '用网易云音乐播放',
    tone: 'coral',
  },
  { icon: Wifi, title: '连接 Wi-Fi', prompt: '连接 Wi-Fi ', tone: 'blue' },
]
const issues: Record<string, string> = {
  mic_error: '无法使用麦克风，正在重试',
  model_error: '离线语音模型未加载',
  loading: '正在加载语音模型',
}
function Switch({
  checked,
  change,
  label,
}: {
  checked: boolean
  change: (value: boolean) => void
  label: string
}) {
  return (
    <button
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={'switch ' + (checked ? 'on' : '')}
      onClick={() => change(!checked)}
    >
      <i />
    </button>
  )
}

function App() {
  const [state, setState] = useState<State>()
  const [settings, showSettings] = useState(false)
  const [draft, setDraft] = useState('')
  const [error, setError] = useState('')
  const [wake, setWake] = useState('')
  const [secret, setSecret] = useState('')
  const [offline, setOffline] = useState(false)
  const [hint, setHint] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const history = useRef<HTMLDivElement>(null)
  const pending = useRef('')
  const timer = useRef(0)
  const toast = (msg: string) => {
    setError(msg)
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setError(''), 3500)
  }
  useEffect(() => {
    let dead = false,
      failures = 0
    async function poll() {
      try {
        const x: State = await api('state')
        if (dead) return
        if (x.pending?.confirm && pending.current !== x.pending.id)
          showSettings(false)
        pending.current = x.pending?.id || ''
        setState(x)
        setOffline(false)
        failures = 0
      } catch {
        if (++failures > 8) setOffline(true)
      }
      if (!dead) window.setTimeout(poll, document.hidden ? 1100 : 380)
    }
    poll()
    return () => {
      dead = true
    }
  }, [])
  const last = state?.messages.at(-1)?.id
  useEffect(() => {
    if (history.current)
      history.current.scrollTop = history.current.scrollHeight
  }, [last, settings, state?.pending?.id])
  const invoke = async (name: string, data?: unknown) => {
    try {
      return await api(name, data)
    } catch {
      toast('操作未完成，请检查设置或稍后重试。')
      return null
    }
  }
  const patch = async (data: object) => {
    const x = await invoke('settings', data)
    if (x) {
      setState((s) => ({ ...s, ...x }))
      return true
    }
    return false
  }
  const submit = async (text = draft, approval?: string) => {
    if (!text.trim()) return
    if (await invoke('submit', { text: text.trim(), approval })) setDraft('')
  }
  const toggle = () => {
    showSettings(!settings)
    setWake(state?.wake || '小鹏小鹏')
    setSecret('')
    setHint('')
  }
  const idle = !state?.messages.length
  const waiting = state?.pending
  const busy = state?.busy && !waiting
  const mic = state?.mic || 'off'
  const live = mic === 'ready'
  const status = offline
    ? '连接中断'
    : !state
      ? '正在启动'
      : state.speaking
        ? live && !waiting?.confirm
          ? '正在播报 · 可直接打断'
          : '正在播报'
        : busy
          ? state.step
          : waiting?.confirm
            ? '等待确认'
            : issues[mic] ||
              (!live
                ? '监听未开启'
                : state.awake
                  ? '正在听，请说…'
                  : '等待唤醒')
  const pref = (
    key: 'listen' | 'speak' | 'screenshots',
    label: string,
    detail: string,
  ) => (
    <div className="row">
      <div>
        {label}
        <small>{detail}</small>
      </div>
      <Switch
        checked={!!state?.[key]}
        label={label}
        change={(v) => patch({ [key]: v })}
      />
    </div>
  )
  return (
    <main>
      <header>
        <div className="brand">
          <span>
            <AudioLines size={18} strokeWidth={2.6} />
          </span>
          小鹏
        </div>
        <div className="toolbar">
          {!idle && !settings && (
            <button
              title="新对话"
              disabled={!!state?.busy}
              onClick={() => {
                invoke('clear')
                setDraft('')
              }}
            >
              <Plus size={18} />
            </button>
          )}
          <button onClick={toggle} title={settings ? '返回' : '设置'}>
            <Settings2 size={17} />
          </button>
          <i />
          <button title="最小化" onClick={() => api('minimize')}>
            <Minus size={17} />
          </button>
          <button
            title="收起到托盘，右键托盘图标可退出"
            onClick={() => api('hide')}
          >
            <X size={17} />
          </button>
        </div>
      </header>
      {offline ? (
        <section className="center">
          <Buddy />
          <h2>暂时连不上本地服务</h2>
          <button className="solid" onClick={() => api('retry')}>
            重新连接
          </button>
        </section>
      ) : settings ? (
        <section className="settings">
          <h2>
            <button onClick={toggle}>
              <ArrowLeft size={19} />
            </button>
            设置
          </h2>
          <div className="scroll">
            <h4>语音与唤醒</h4>
            <article>
              {pref('listen', '后台监听', '本机离线识别，关闭窗口后仍可唤醒')}
              <div className="row">
                <div>
                  唤醒词<small>建议 4 至 6 个汉字</small>
                </div>
                <div className="edit">
                  <input
                    aria-label="唤醒词"
                    value={wake}
                    maxLength={12}
                    onChange={(e) => setWake(e.target.value)}
                  />
                  <button
                    title="保存唤醒词"
                    disabled={wake === state?.wake}
                    onClick={async () => {
                      if (!/^[\u4e00-\u9fffA-Za-z0-9]{2,12}$/.test(wake))
                        toast('请输入 2 至 12 位中文、字母或数字')
                      else if (await patch({ wake })) toast('唤醒词已更新')
                    }}
                  >
                    <Check size={17} />
                  </button>
                </div>
              </div>
              {pref('speak', '语音播报', '离线中文女声，开启监听后可直接插话')}
            </article>
            <h4>模型与隐私</h4>
            <article>
              <div className="row">
                <div>
                  {state?.model || 'DeepSeek'}
                  <small>
                    {state?.configured ? '密钥已配置' : '请配置 API 密钥'}
                  </small>
                </div>
                <KeyRound size={18} />
              </div>
              <div className="key">
                <input
                  type="password"
                  autoComplete="off"
                  placeholder={
                    state?.configured
                      ? '输入新密钥以替换'
                      : '输入 DeepSeek API 密钥'
                  }
                  value={secret}
                  onChange={(e) => {
                    setSecret(e.target.value)
                    setHint('')
                  }}
                />
                <button
                  disabled={!secret.trim()}
                  onClick={async () => {
                    if (await patch({ apiKey: secret.trim() })) {
                      setSecret('')
                      setHint('密钥已加密保存')
                    }
                  }}
                >
                  保存
                </button>
              </div>
              {hint && <small>{hint}</small>}
              {pref(
                'screenshots',
                '截图辅助',
                '控件不足时允许发送目标窗口截图',
              )}
              <p>
                桌面任务会将指令和所需窗口控件文字发送给
                DeepSeek。原始录音不上传、不保存。
              </p>
            </article>
            <h4>系统</h4>
            <article>
              <div className="row">
                <div>
                  登录 Windows 时启动<small>启动后收起到系统托盘</small>
                </div>
                <Switch
                  label="开机自启"
                  checked={!!state?.startup}
                  change={async (v) => {
                    const ok = await invoke('startup', v)
                    if (ok !== v) toast('请检查 Windows 启动应用权限')
                  }}
                />
              </div>
              <div className="row">
                <div>
                  网络偏好
                  <small>{state?.preference || '连接成功后自动记住'}</small>
                </div>
                <button
                  className="link"
                  onClick={async () => {
                    if (await patch({ clearMemory: true }))
                      toast('已清除网络偏好')
                  }}
                >
                  清除记忆
                </button>
              </div>
              <button className="row full" onClick={() => api('logs')}>
                <FileText size={16} />
                本地日志
                <ChevronRight size={17} />
              </button>
            </article>
            <p>按 Ctrl + Alt + Esc 停止任务。右键托盘图标退出小鹏。</p>
          </div>
        </section>
      ) : (
        <>
          {idle ? (
            <section className="home">
              <div className="intro">
                <Buddy active={live} />
                <h1>嗨，我是小鹏</h1>
                <span className="subtitle">
                  {live
                    ? '说「' + state?.wake + '」就能叫我'
                    : '今天想让我帮你做点什么？'}
                </span>
                <button
                  className={'listen ' + (state?.listen ? 'enabled' : '')}
                  disabled={!state}
                  onClick={() => patch({ listen: !state?.listen })}
                >
                  {state?.listen ? <Mic size={16} /> : <MicOff size={16} />}
                  {state?.listen ? status : state ? '开启语音唤醒' : status}
                </button>
              </div>
              <div className="examples">
                <h3>试试这些</h3>
                <div>
                  {shortcuts.map((item) => (
                    <button
                      key={item.title}
                      onClick={() => {
                        setDraft(item.prompt)
                        input.current?.focus()
                      }}
                    >
                      <span className={item.tone}>
                        <item.icon size={21} strokeWidth={2.2} />
                      </span>
                      {item.title}
                    </button>
                  ))}
                </div>
              </div>
            </section>
          ) : (
            <section className="dialog">
              <div className="livebar">
                <button
                  onClick={() => patch({ listen: !state?.listen })}
                  title="切换语音监听"
                >
                  {live ? <Mic size={14} /> : <MicOff size={14} />}
                  {status}
                </button>
                {(state?.busy || state?.speaking) && (
                  <button onClick={() => invoke('cancel')}>
                    <Square size={11} />
                    {state.busy ? '停止任务' : '停止播报'}
                  </button>
                )}
              </div>
              <div ref={history} className="history">
                {state?.messages.map((m) => (
                  <div key={m.id} className={'bubble ' + m.role}>
                    {m.text}
                  </div>
                ))}
                {busy && (
                  <div className="progress">
                    <Clock3 size={13} />
                    {state?.step || '正在执行'}
                    <i>···</i>
                  </div>
                )}
                {waiting && (
                  <div className="options">
                    {waiting.options.map((v, i) => (
                      <button
                        key={i}
                        onClick={() =>
                          submit(v, waiting.confirm ? waiting.id : undefined)
                        }
                      >
                        {v}
                      </button>
                    ))}
                    <button onClick={() => invoke('cancel')}>取消</button>
                  </div>
                )}
              </div>
            </section>
          )}
          <footer>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                submit()
              }}
            >
              <input
                ref={input}
                value={draft}
                maxLength={1200}
                disabled={!state || !!busy || waiting?.confirm}
                onChange={(e) => setDraft(e.target.value)}
                aria-label="输入指令"
                placeholder={
                  waiting?.confirm
                    ? '请先核对上方操作'
                    : busy
                      ? '正在执行任务…'
                      : waiting
                        ? '直接回复小鹏…'
                        : '给小鹏发个指令…'
                }
              />
              <button
                className="send"
                disabled={!draft.trim() || !!busy || waiting?.confirm}
                title="发送指令"
              >
                <ArrowUp strokeWidth={2.5} size={21} />
              </button>
            </form>
            <small>
              {waiting?.confirm
                ? '确认后才会继续操作'
                : waiting && state.awake
                  ? '可直接回答，无需重复唤醒词'
                  : issues[mic] ||
                    (!state?.listen
                      ? '开启后可说「' +
                        (state?.wake || '小鹏小鹏') +
                        '，帮我打开热点」'
                      : '语音在本机识别 · 收起后仍可唤醒')}
            </small>
          </footer>
        </>
      )}
      {error && <div className="toast">{error}</div>}
    </main>
  )
}
createRoot(document.querySelector('#root')!).render(<App />)
