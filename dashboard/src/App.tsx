import { useEffect, useRef, useState } from 'react'

// --- SERVER-ROUTES (enligt server/README.md) ---
const API_EVENTS = '/api/events?limit=500'
const API_STATUS = '/api/status'
const API_ALARM = '/api/alarm'
const API_CLEAR = '/api/clear'

// --- JETSON-STRÖM ---
// MJPEG-flödet som jetson/main.py serverar (stream_server.py). Default är
// Nano:n över Tailscale; adressen går att byta i Adminläge och sparas lokalt.
const DEFAULT_JETSON_STREAM = 'http://100.112.167.53:8080/stream'
const JETSON_URL_KEY = 'jetsonStreamUrl'

const paths = {
  face: 'M8 3H5a2 2 0 0 0-2 2v3 M16 3h3a2 2 0 0 1 2 2v3 M21 16v3a2 2 0 0 1-2 2h-3 M8 21H5a2 2 0 0 1-2-2v-3 M8 9h.01 M16 9h.01 M9 14a4 4 0 0 0 6 0',
  screen: 'M3 4h18v13H3z M8 21h8 M12 17v4',
  chart: 'M3 3v18h18 M8 15v-3 M13 15V8 M18 15V5',
  warning: 'm12 3 10 17H2L12 3Z M12 9v4 M12 16h.01',
  pulse: 'M2 12h5l3-7 4 14 3-7h5',
  phone: 'M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z M11 18h2',
  clock: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z M12 6v6l4 2',
  list: 'M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01',
  settings: 'M4 6h16 M4 12h16 M4 18h16 M8 4v4 M16 10v4 M10 16v4',
  camera: 'M3 6h12v12H3z M15 10l6-4v12l-6-4',
  trash: 'M4 6h16 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7',
  expand: 'M9 3H3v6 M15 3h6v6 M21 15v6h-6 M3 15v6h6',
}

function Icon({ name, size = 20 }: { name: keyof typeof paths; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>
}

const hour = 3_600_000
const clock = new Intl.DateTimeFormat('sv-SE', { hour: '2-digit', minute: '2-digit' })
const defaultAreas = ['Huvudentré', 'Sidoentré', 'Reception']
const kinds = ['Person', 'Objekt'] as const
type Status = 'Matchad' | 'Granska' | 'Granskad' | 'Registrerad'
type Event = { id: number; at: number; title: string; kind: typeof kinds[number]; area: string; object?: string; status: Status }

type ServerEvent = {
  id?: number
  object?: string
  label?: string
  event?: string
  confidence?: number
  timestamp?: string | number
  received_at?: string | number
  ts?: string | number
  device?: string
}

type ServerStatusResponse = {
  status?: unknown
  alarm_enabled?: boolean
  alert?: boolean
}

function parseTimestamp(ts: string | number | undefined): number {
  if (typeof ts === 'number') return ts < 1e12 ? ts * 1000 : ts
  if (typeof ts === 'string' && ts.trim() !== '') {
    const normalized = ts.includes(' ') && !ts.includes('T') ? ts.replace(' ', 'T') : ts
    const parsed = Date.parse(normalized)
    if (!Number.isNaN(parsed)) return parsed
  }
  return Date.now()
}

function extractPersonCount(data: unknown): number {
  if (!data || typeof data !== 'object') return 0
  if (Array.isArray(data)) return data.reduce((sum, item) => sum + extractPersonCount(item), 0)
  const obj = data as Record<string, unknown>
  if (typeof obj.person === 'number') return obj.person
  if (typeof obj.count_in_room === 'number') return obj.count_in_room
  if (obj.counts && typeof obj.counts === 'object') return extractPersonCount(obj.counts)
  return Object.values(obj).reduce<number>((sum, val) => (typeof val === 'object' && val !== null ? sum + extractPersonCount(val) : sum), 0)
}

function mapServerEvent(raw: ServerEvent, index: number): Event {
  const rawLabel = raw.object ?? raw.label ?? 'Okänd'
  const normalized = rawLabel.toLowerCase()
  const isPerson = normalized.includes('person') && !normalized.includes('ej') && !normalized.includes('non')
  const action = raw.event ? ` · ${raw.event}` : ''
  const confText = typeof raw.confidence === 'number' ? ` (${Math.round(raw.confidence * 100)}%)` : ''
  const baseTitle = isPerson ? 'Person' : rawLabel

  return {
    id: raw.id ?? index,
    at: parseTimestamp(raw.received_at ?? raw.timestamp ?? raw.ts),
    title: `${baseTitle}${action}${confText}`,
    kind: isPerson ? 'Person' : 'Objekt',
    area: raw.device || 'Huvudentré',
    object: rawLabel,
    status: isPerson ? 'Matchad' : 'Granska',
  }
}

const scenarios = [
  { label: 'Känd person', title: 'Känd person registrerad', kind: 'Person', status: 'Matchad', icon: 'face' },
  { label: 'Mobil', title: 'Mobil upptäckt', kind: 'Objekt', status: 'Granska', icon: 'phone' },
  { label: 'Ej person', title: 'Ryggsäck i passage', kind: 'Objekt', status: 'Granska', icon: 'warning' },
] as const

function StatusLabel({ status, dark }: { status: Status; dark: boolean }) {
  const color = status === 'Granska'
    ? dark ? 'bg-amber-950 text-amber-200' : 'bg-amber-100 text-amber-900'
    : status === 'Matchad'
      ? dark ? 'bg-teal-950 text-teal-200' : 'bg-teal-100 text-teal-900'
      : dark ? 'bg-slate-800 text-slate-200' : 'bg-slate-100 text-slate-700'
  return <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-semibold ${color}`}><span aria-hidden="true" className="size-1.5 rounded-full bg-current" />{status}</span>
}

function Chart({ events, now, span }: { events: Event[]; now: number; span: number }) {
  const step = span / 12
  const buckets = Array.from({ length: 12 }, (_, index) => events.filter(event => {
    const age = (now - event.at) / hour
    return age >= span - (index + 1) * step && age < span - index * step
  }).length)
  const max = Math.max(4, Math.ceil(Math.max(...buckets) / 4) * 4)
  // The whole app is dark green now, so the grid lines keep the dark variant.
  const line = 'border-slate-700/80'
  return <figure className="mt-6" aria-label={`Stapeldiagram. Antal händelser per ${step === 1 ? 'timme' : `${step} timmar`}, från äldst till nyast: ${buckets.join(', ')}.`}>
    <div aria-hidden="true" className="relative grid h-36 grid-rows-4 sm:h-44">
      {[max, max * .75, max / 2, max / 4].map(value => <div key={value} className="flex items-start gap-2"><span className="relative -top-2 w-5 text-right text-xs tabular-nums">{value}</span><div className={`mt-px flex-1 border-t ${line}`} /></div>)}
      <div className={`absolute inset-y-0 right-0 left-7 grid grid-cols-12 items-end gap-1.5 border-b px-1 sm:gap-3 ${line}`}>
        {buckets.map((value, index) => <div key={index} className="mx-auto w-full max-w-9 rounded-t-[4px] bg-linear-to-t from-emerald-700 to-emerald-300" style={{ height: `${value / max * 100}%` }} />)}
      </div>
      <span className="absolute top-full -mt-2 w-5 text-right text-xs tabular-nums">0</span>
    </div>
    <figcaption aria-hidden="true" className="mt-3 ml-7 flex justify-between gap-2 text-xs tabular-nums">
      {[span, span * .75, span / 2, span / 4, 0].map(age => <span key={age}>{clock.format(now - age * hour)}</span>)}
    </figcaption>
  </figure>
}

type Camera = { stream: MediaStream | null; pending: boolean; interrupted: boolean; error: string }
const idleCamera: Camera = { stream: null, pending: false, interrupted: false, error: '' }

function CameraPreview({ enabled, camera, onStart, onStop }: { enabled: boolean; camera: Camera; onStart: () => void; onStop: () => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const [full, setFull] = useState(false)
  const [fullError, setFullError] = useState('')
  const { stream, pending, interrupted, error } = camera
  useEffect(() => {
    const sync = () => setFull(document.fullscreenElement === stage.current)
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])
  useEffect(() => {
    const element = video.current
    if (!element || !stream) return
    element.srcObject = stream
    return () => { element.srcObject = null }
  }, [stream])

  async function toggleFullscreen() {
    try {
      setFullError('')
      if (document.fullscreenElement === stage.current) await document.exitFullscreen()
      else await stage.current?.requestFullscreen()
    } catch {
      setFullError('Helskärm kunde inte öppnas i den här vyn.')
    }
  }

  const state = !enabled ? 'Avstängd' : error ? 'Kamerafel' : pending ? 'Ansluter' : interrupted ? 'Bild avbruten' : stream ? 'Live' : 'Redo'

  return <section aria-labelledby="live-heading" className="grid overflow-hidden rounded-xl border border-emerald-800/70 bg-[#122c20] lg:grid-cols-[minmax(15rem,2fr)_minmax(0,3fr)]">
    <div className="flex flex-col items-start justify-center gap-3 p-5 sm:p-7">
      <p role="status" className="flex items-center gap-2 rounded-full border border-slate-700 bg-[#10251c] px-2.5 py-1 text-xs font-bold tracking-wider text-emerald-200 uppercase">
        <span aria-hidden="true" className={`size-2 rounded-full ${interrupted || error ? 'bg-amber-300' : stream ? 'bg-emerald-300' : 'bg-slate-400'}`} />
        {state}
      </p>
      <h2 id="live-heading" className="text-2xl font-bold tracking-tight sm:text-3xl">Livebild från kameran</h2>
      {stream && <p className="max-w-full text-sm font-semibold text-emerald-200 [overflow-wrap:anywhere]">{stream.getVideoTracks()[0]?.label || 'Lokal kamera'}</p>}
      <p className="max-w-sm text-sm leading-relaxed text-slate-300">Bilden visas bara här i webbläsaren. Inget ljud tas upp och ingen video sparas.</p>
      {!enabled ? <p className="text-sm font-semibold text-emerald-200">Kameran är avstängd i Adminläge.</p> :
        <button type="button" onClick={stream || pending ? onStop : onStart} className="mt-1 flex min-h-11 cursor-pointer items-center gap-2 rounded-lg bg-emerald-300 px-4 text-sm font-bold text-emerald-950 hover:bg-emerald-200"><Icon name="camera" size={18} />{stream ? 'Stoppa livebild' : pending ? 'Avbryt start' : error ? 'Försök igen' : 'Starta livebild'}</button>}
      {error && <p role="alert" className="text-sm font-medium text-amber-200">{error}</p>}
      {fullError && <p role="alert" className="text-sm font-medium text-amber-200">{fullError}</p>}
    </div>
    <div ref={stage} className="relative flex min-h-52 items-center justify-center border-t border-emerald-800/70 bg-[#091b12] bg-[radial-gradient(circle_at_center,#234734_1px,transparent_1px)] bg-size-[19px_19px] lg:min-h-64 lg:border-t-0 lg:border-l">
      {stream ? <video ref={video} autoPlay playsInline muted aria-label="Webbkamerans livebild" className={full ? 'h-full w-full bg-black object-contain' : 'aspect-video max-h-[55vh] w-full bg-[#091b12] object-contain'} /> :
        <div className="mx-4 flex flex-col items-center gap-3 rounded-xl border border-slate-700 bg-[#0c2318] px-5 py-4 text-center text-sm text-slate-200"><span className="text-emerald-300"><Icon name="camera" size={26} /></span>{pending ? 'Väntar på kameran' : 'Ingen kamerabild visas'}</div>}
      {stream && !interrupted && <p className="absolute inset-x-4 top-4 w-fit rounded-lg bg-slate-950 px-3 py-2 text-sm font-semibold text-emerald-100">Lokal bild · Ingen Jetson-analys</p>}
      {interrupted && <p className="absolute inset-x-4 top-4 w-fit rounded-lg bg-amber-950 px-3 py-2 text-sm font-semibold text-amber-100">Ingen bildsignal just nu</p>}
      {(stream || full) && document.fullscreenEnabled && <button type="button" onClick={toggleFullscreen} className="absolute right-3 bottom-3 flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-slate-600 bg-slate-950 px-3 text-sm font-semibold text-slate-50 hover:bg-slate-800"><Icon name="expand" size={16} />{full ? 'Avsluta helskärm' : 'Helskärm'}</button>}
    </div>
  </section>
}

function JetsonFeed({ url }: { url: string }) {
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  return <section aria-labelledby="jetson-heading" className="grid overflow-hidden rounded-xl border border-emerald-800/70 bg-[#122c20] lg:grid-cols-[minmax(15rem,2fr)_minmax(0,3fr)]">
    <div className="flex flex-col items-start justify-center gap-3 p-5 sm:p-7">
      <p role="status" className="flex items-center gap-2 rounded-full border border-slate-700 bg-[#10251c] px-2.5 py-1 text-xs font-bold tracking-wider text-emerald-200 uppercase">
        <span aria-hidden="true" className={`size-2 rounded-full ${failed ? 'bg-amber-300' : 'bg-emerald-300'}`} />
        {failed ? 'Kamerafel' : 'Live'}
      </p>
      <h2 id="jetson-heading" className="text-2xl font-bold tracking-tight text-white sm:text-3xl">Livebild från Jetson</h2>
      <p className="max-w-full text-sm font-semibold text-emerald-200 [overflow-wrap:anywhere]">{url}</p>
      <p className="max-w-sm text-sm leading-relaxed text-slate-300">Analysen körs på Jetson Nano:en. Bilden kommer direkt från kameran dit med detektionsrutor.</p>
      {failed && <>
        <p role="alert" className="text-sm font-medium text-amber-200">Kan inte nå Jetson-strömmen. Kontrollera att main.py körs på Nano:n och att port 8080 är öppen över Tailscale. Adressen ändras i Adminläge.</p>
        <button type="button" onClick={() => { setFailed(false); setAttempt(value => value + 1) }} className="mt-1 flex min-h-11 cursor-pointer items-center gap-2 rounded-lg bg-emerald-300 px-4 text-sm font-bold text-emerald-950 hover:bg-emerald-200"><Icon name="camera" size={18} />Försök igen</button>
      </>}
    </div>
    <div className="relative flex min-h-52 items-center justify-center border-t border-emerald-800/70 bg-[#091b12] bg-[radial-gradient(circle_at_center,#234734_1px,transparent_1px)] bg-size-[19px_19px] lg:min-h-64 lg:border-t-0 lg:border-l">
      {failed ? <div className="mx-4 flex flex-col items-center gap-3 rounded-xl border border-slate-700 bg-[#0c2318] px-5 py-4 text-center text-sm text-slate-200"><span className="text-emerald-300"><Icon name="camera" size={26} /></span>Ingen Jetson-bild</div> :
        <img key={attempt} src={url} alt="Livebild med detektionsrutor från Jetson" onLoad={() => setFailed(false)} onError={() => setFailed(true)} className="aspect-video max-h-[55vh] w-full bg-[#091b12] object-contain" />}
      {!failed && <p className="absolute inset-x-4 top-4 w-fit rounded-lg bg-slate-950 px-3 py-2 text-sm font-semibold text-emerald-100">Jetson-analysis · detektionsrutor ingår</p>}
    </div>
  </section>
}

const detections = [
  { label: 'Känd person', detail: 'Person · exempeldetektion', box: [37, 48, 125, 175], color: '#6ee7b7' },
  { label: 'Mobil', detail: 'Objekt · exempeldetektion', box: [187, 83, 92, 106], color: '#a3e635' },
  { label: 'Ej person', detail: 'Objekt · ryggsäck', box: [303, 146, 66, 71], color: '#fcd34d' },
] as const

function DetectionExample({ onSimulate, canSimulate, announcement }: { onSimulate: (scenario: typeof scenarios[number]) => void; canSimulate: boolean; announcement: string }) {
  const [selected, setSelected] = useState<number | null>(null)
  const [boxes, setBoxes] = useState(true)
  return <section aria-labelledby="example-heading" className="overflow-hidden rounded-xl border border-slate-700/80 bg-[#132c21]">
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-700/80 p-4 sm:px-5">
      <div><p className="text-xs font-bold tracking-wider text-emerald-300 uppercase">Testläge · Exempelbild</p><h2 id="example-heading" className="mt-1 text-xl font-bold">Detektionsrutor</h2></div>
      <button type="button" aria-pressed={boxes} onClick={() => setBoxes(value => !value)} className="min-h-11 cursor-pointer rounded-lg border border-slate-600 px-3 text-sm font-semibold text-slate-100 hover:bg-slate-800">Visa rutor<span aria-hidden="true">: {boxes ? 'på' : 'av'}</span></button>
    </div>
    <div className="grid lg:grid-cols-[minmax(0,1fr)_minmax(16rem,0.55fr)]">
      <svg role="img" aria-label="Illustrerad entré med exempel på en person, en mobil och en ryggsäck." viewBox="0 0 420 240" className="block h-full min-h-48 w-full bg-[#0b2117]">
        <defs><pattern id="floor-lines" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0v24" fill="none" stroke="#254637" strokeWidth="0.7" /></pattern></defs>
        <path d="M0 0h420v240H0z" fill="#132f23" /><path d="M0 167h420v73H0z" fill="url(#floor-lines)" />
        <path d="M28 168V27h144v141 M33 33h133v134H33z M100 33v134 M287 37h98v129h-98z M335 37v129 M287 102h98" fill="none" stroke="#365a47" strokeWidth="3" />
        <path d="M0 167h420" stroke="#365a47" /><ellipse cx="100" cy="218" rx="49" ry="7" fill="#10261c" />
        <circle cx="100" cy="82" r="18" fill="#698e78" /><path d="M80 111q20-12 40 0l12 43-14 4-7-20v30l7 44h-17l-4-32-5 32H76l7-45v-27l-8 19-14-5z" fill="#547664" />
        <path d="M211 96h42a6 6 0 0 1 6 6v74a6 6 0 0 1-6 6h-42a6 6 0 0 1-6-6v-74a6 6 0 0 1 6-6z" fill="#6d9178" /><path d="M212 110h40v50h-40z" fill="#547664" /><circle cx="232" cy="171" r="3.5" fill="#547664" />
        <path d="M324 176v-5a10 10 0 0 1 20 0v5 M311 190q1-16 22-16h4q17 0 19 16l2 17h-47z" fill="#607b67" stroke="#7a9581" strokeWidth="2" />
        {boxes && detections.map(({ label, box: [x, y, width, height], color }, index) => <g key={label} opacity={selected === null || selected === index ? 1 : 0.42}>
          <rect x={x} y={y} width={width} height={height} rx="3" fill="none" stroke={color} strokeWidth={selected === index ? 2.5 : 1.5} />
          <rect x={x} y={y - 18} width={Math.max(width, 72)} height="18" rx="2" fill={color} />
          <text x={x + 4} y={y - 5} fontSize="12" fontWeight="700" fill="#0b2117">{label}</text>
        </g>)}
      </svg>
      <div className="p-4 sm:p-5">
        <h3 className="text-sm font-bold">Tre exempelklasser</h3>
        <div className="mt-2 space-y-2">
          {detections.map((item, index) => <button key={item.label} type="button" aria-pressed={selected === index} onClick={() => { setSelected(selected === index ? null : index); setBoxes(true) }} className={`flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg border px-3 py-1.5 text-left text-sm ${selected === index ? 'border-emerald-400 bg-emerald-900/40' : 'border-slate-600 hover:bg-slate-800'}`}>
            <span className="size-3 shrink-0 rounded-sm border border-slate-600" aria-hidden="true" style={{ backgroundColor: item.color }} />
            <span><strong className="block">{item.label}</strong><span className="text-slate-400">{item.detail}</span></span>
          </button>)}
        </div>
        {selected !== null && <button type="button" disabled={!canSimulate} onClick={() => onSimulate(scenarios[selected])} className="mt-3 min-h-11 cursor-pointer rounded-lg bg-emerald-300 px-3 text-sm font-semibold text-emerald-950 hover:bg-emerald-200 disabled:cursor-not-allowed disabled:bg-slate-600 disabled:text-slate-300">Logga vald testhändelse</button>}
        <p role="status" className="mt-2 text-sm text-slate-300">{!canSimulate ? 'Kameran är avstängd i Adminläge. Exempelbilden går fortfarande att granska.' : announcement || 'Rutorna hör till exempelbilden, inte webbkameran.'}</p>
      </div>
    </div>
  </section>
}

function AdminPanel({ cameraOn, camera, devices, deviceId, onDevice, jetsonUrl, onJetsonUrl, classState, classError, onToggleClass, demo, onDemo, alarmOn, onAlarm, total, onStart, onToggle, onClear }: { cameraOn: boolean; camera: Camera; devices: MediaDeviceInfo[]; deviceId: string; onDevice: (id: string) => void; jetsonUrl: string; onJetsonUrl: (url: string) => void; classState: { all: string[]; enabled: string[] } | null; classError: string; onToggleClass: (name: string) => void; demo: boolean; onDemo: () => void; alarmOn: boolean; onAlarm: () => void; total: number; onStart: () => void; onToggle: () => void; onClear: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const logHeading = useRef<HTMLHeadingElement>(null)
  const [cleared, setCleared] = useState(false)
  return <div className="space-y-5">
    <div>
      <p className="mb-2 text-sm font-bold tracking-[0.16em] text-emerald-300 uppercase">03 / Administration</p>
      <h1 className="text-[clamp(1.9rem,4vw,3.5rem)] leading-tight font-bold tracking-[-0.045em]">Adminläge</h1>
      <p className="mt-2 text-base text-slate-400">Hantera kameran, larmet och serverns händelselogg.</p>
    </div>

    <div className="grid gap-4 lg:grid-cols-2">
      <section className="flex flex-col rounded-xl border border-slate-700/80 bg-[#132c21] p-5 sm:p-6" aria-labelledby="camera-heading">
        <span className="mb-4 grid size-10 place-items-center rounded-lg bg-emerald-400/15 text-emerald-200"><Icon name="camera" /></span>
        <h2 id="camera-heading" className="text-xl font-bold tracking-tight">Kamera</h2>
        <p className="mt-2 mb-5 text-sm leading-relaxed text-slate-400">När du stänger av kameran stoppas livebilden och inga nya testhändelser kan läggas till. Befintlig logg ligger kvar.</p>
        <label className="mb-4 grid gap-1 text-sm font-semibold">Videokälla
          <select value={deviceId} disabled={camera.pending} onChange={event => onDevice(event.target.value)} className="min-h-11 w-full rounded-lg border border-slate-600 bg-[#0d241a] px-3 text-sm font-medium text-slate-100">
            <option value="">Webbläsarens standardkamera</option>
            {deviceId && !devices.some(device => device.deviceId === deviceId) && <option value={deviceId}>Vald kamera (inte tillgänglig)</option>}
            {devices.map((device, index) => <option key={device.deviceId} value={device.deviceId}>{device.label || `Kamera ${index + 1}`}</option>)}
          </select>
          <span className="font-normal text-slate-400">Tillåt kameraåtkomst för att se tillgängliga kameror. Om livebilden är igång byts källan direkt.</span>
        </label>
        <label className="mb-4 grid gap-1 text-sm font-semibold">Jetson-ströme (MJPEG)
          <input type="url" value={jetsonUrl} onChange={event => onJetsonUrl(event.target.value)} placeholder={DEFAULT_JETSON_STREAM} className="min-h-11 w-full rounded-lg border border-slate-600 bg-[#0d241a] px-3 text-sm font-medium text-slate-100" />
          <span className="font-normal text-slate-400">Adressen till Jetsonens flöde, t.ex. http://nano-desktop:8080/stream. Sparas i den här webbläsaren.</span>
        </label>
        {camera.error && <p role="alert" className="mb-4 text-sm font-medium text-amber-200">{camera.error}</p>}
        <div className="mt-auto flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
          <span role="status" className={`inline-flex items-center gap-2 rounded-md px-2.5 py-1 text-sm font-semibold ${camera.stream && !camera.interrupted ? 'bg-emerald-400/15 text-emerald-200' : 'bg-slate-800 text-slate-200'}`}><span aria-hidden="true" className="size-2 rounded-full bg-current" />{camera.error ? 'Kamerafel' : camera.pending ? 'Ansluter' : camera.interrupted ? 'Bild avbruten' : camera.stream ? 'Livebild på' : cameraOn ? 'Redo för livebild' : 'Kamera avstängd'}</span>
          <div className="flex flex-wrap gap-2">
            {cameraOn && !camera.stream && !camera.pending && <button type="button" onClick={onStart} className="min-h-11 cursor-pointer rounded-lg border border-emerald-500 px-4 text-sm font-semibold text-emerald-200 hover:bg-slate-800">Starta livebild</button>}
            <button type="button" onClick={onToggle} className="min-h-11 cursor-pointer rounded-lg bg-emerald-300 px-4 text-sm font-semibold text-emerald-950 hover:bg-emerald-200">{cameraOn ? 'Stäng av kameran' : 'Slå på kameran'}</button>
          </div>
        </div>
      </section>

      <section className="flex flex-col rounded-xl border border-slate-700/80 bg-[#132c21] p-5 sm:p-6" aria-labelledby="log-heading">
        <span className="mb-4 grid size-10 place-items-center rounded-lg bg-red-500/15 text-red-300"><Icon name="trash" /></span>
        <h2 id="log-heading" tabIndex={-1} ref={logHeading} className="text-xl font-bold tracking-tight">Händelselogg</h2>
        <p className="mt-2 mb-5 text-sm leading-relaxed text-slate-400">Rensar alla sparade händelser i serverns databas. Live-räknaren och larminställningen ligger kvar.</p>
        <div className="mt-auto flex flex-wrap items-center justify-between gap-3 border-t border-slate-700/80 pt-4">
          <span role="status" className="text-sm font-semibold text-slate-300">{cleared && total === 0 ? 'Loggen har rensats.' : `${total} ${total === 1 ? 'händelse' : 'händelser'} i loggen`}</span>
          <button type="button" disabled={!total} onClick={() => dialog.current?.showModal()} className="min-h-11 cursor-pointer rounded-lg border border-red-500/60 px-4 text-sm font-semibold text-red-300 hover:bg-red-950/40 disabled:cursor-not-allowed disabled:border-slate-700 disabled:text-slate-500">Rensa alla loggar</button>
        </div>
      </section>
    </div>

    <section className="rounded-xl border border-slate-700/80 bg-[#132c21] p-5 sm:p-6" aria-labelledby="classes-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="classes-heading" className="text-xl font-bold tracking-tight">Detektionsklasser</h2>
          <p className="mt-1 text-sm text-slate-400">Välj vad Jetsonens kamera ska leta efter. Ändringen gäller direkt på Nano:n; avstängda objekt får ett sista "disappeared"-händelse när de försvinner.</p>
        </div>
        <span role="status" className={`inline-flex items-center gap-2 rounded-md px-2.5 py-1 text-sm font-semibold ${classError ? 'bg-red-500/15 text-red-300' : classState ? 'bg-emerald-400/15 text-emerald-200' : 'bg-slate-800 text-slate-200'}`}><span aria-hidden="true" className="size-2 rounded-full bg-current" />{classError ? 'Jetson ej nåbar' : classState ? `${classState.enabled.length} av ${classState.all.length} aktiva` : 'Hämtar klasser...'}
        </span>
      </div>
      {classError && <p role="alert" className="mt-3 text-sm font-medium text-amber-200">{classError}</p>}
      {classState && <div className="mt-4 flex flex-wrap gap-2">
        {classState.all.map(name => {
          const on = classState.enabled.includes(name)
          return <button key={name} type="button" role="switch" aria-checked={on} aria-label={`Detektera ${name}`} onClick={() => onToggleClass(name)} className={`flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border px-3 text-sm font-semibold ${on ? 'border-emerald-400 bg-emerald-400/15 text-emerald-100' : 'border-slate-600 text-slate-400 hover:bg-slate-800'}`}>
            <span aria-hidden="true" className={`flex h-5 w-9 items-center rounded-full p-0.5 ${on ? 'justify-end bg-emerald-400' : 'bg-slate-600'}`}><span className="size-4 rounded-full bg-white" /></span>{name}
          </button>
        })}
      </div>}
    </section>

    <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-700/80 bg-[#132c21] p-5 sm:p-6" aria-labelledby="alarm-heading">
      <div><h2 id="alarm-heading" className="text-xl font-bold tracking-tight">Larm på storskärmen</h2>
        <p className="mt-1 text-sm text-slate-400">Synkad med servern. När larmet är på utlöses en röd varning så fort en person finns i rummet.</p></div>
      <button type="button" role="switch" aria-checked={alarmOn} aria-label="Larm på storskärmen" onClick={onAlarm} className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-slate-600 px-3 text-sm font-semibold hover:bg-slate-800">
        <span aria-hidden="true" className={`flex h-5 w-9 items-center rounded-full p-0.5 ${alarmOn ? 'justify-end bg-emerald-700' : 'justify-start bg-slate-600'}`}><span className="size-4 rounded-full bg-white" /></span>Larm: {alarmOn ? 'på' : 'av'}
      </button>
    </section>

    <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-700/80 bg-[#132c21] p-5 sm:p-6" aria-labelledby="source-heading">
      <div><h2 id="source-heading" className="text-xl font-bold tracking-tight">Händelsevisning</h2>
        <p className="mt-1 text-sm text-slate-400">Styr om händelselogg, grafer och räkneverk ska visas i gränssnittet.</p></div>
      <button type="button" role="switch" aria-checked={demo} aria-label="Visa händelser" onClick={onDemo} className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-slate-600 px-3 text-sm font-semibold hover:bg-slate-800">
        <span aria-hidden="true" className={`flex h-5 w-9 items-center rounded-full p-0.5 ${demo ? 'justify-end bg-emerald-700' : 'justify-start bg-slate-600'}`}><span className="size-4 rounded-full bg-white" /></span>Aktiv: {demo ? 'på' : 'av'}
      </button>
    </section>

    <dialog ref={dialog} aria-labelledby="clear-title" aria-describedby="clear-description" className="m-auto w-[calc(100%-2rem)] max-w-md rounded-xl border border-slate-700/80 bg-[#132c21] p-5 text-slate-50 shadow-xl backdrop:bg-slate-950/60 sm:p-6">
      <h2 id="clear-title" className="text-xl font-bold">Rensa alla loggar?</h2>
      <p id="clear-description" className="mt-2 text-sm leading-relaxed text-slate-400">Det här tar bort {total === 1 ? '1 händelse' : `alla ${total} händelser`} från serverns databas. Åtgärden går inte att ångra.</p>
      <form method="dialog" className="mt-5 flex flex-wrap justify-end gap-2">
        <button autoFocus className="min-h-11 cursor-pointer rounded-lg border border-slate-600 px-4 text-sm font-semibold hover:bg-slate-800">Avbryt</button>
        <button type="button" onClick={() => {
          dialog.current?.close()
          onClear()
          setCleared(true)
          logHeading.current?.focus()
        }} className="min-h-11 cursor-pointer rounded-lg bg-red-700 px-4 text-sm font-semibold text-white hover:bg-red-800">Ja, rensa loggen</button>
      </form>
    </dialog>
  </div>
}

export default function App() {
  const [view, setView] = useState<'presentation' | 'analysis' | 'admin'>('presentation')
  const [cameraOn, setCameraOn] = useState(true)
  const [camera, setCamera] = useState<Camera>(idleCamera)
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [deviceId, setDeviceId] = useState('')
  const [demo, setDemo] = useState(true)
  const [analysisFeed, setAnalysisFeed] = useState<'example' | 'camera' | 'jetson'>('example')
  const [jetsonUrl, setJetsonUrl] = useState(() => window.localStorage.getItem(JETSON_URL_KEY) || DEFAULT_JETSON_STREAM)
  const [alarmOn, setAlarmOn] = useState(false)
  const [serverAlert, setServerAlert] = useState(false)
  const [connected, setConnected] = useState(false)
  const [countInRoom, setCountInRoom] = useState(0)
  const streamRef = useRef<MediaStream | null>(null)
  const requestVersion = useRef(0)

  useEffect(() => {
    const media = navigator.mediaDevices
    let mounted = true
    const refresh = () => {
      void media?.enumerateDevices().then(items => {
        if (mounted) setDevices(items.filter(device => device.kind === 'videoinput' && device.deviceId !== ''))
      }).catch(() => {})
    }
    refresh()
    media?.addEventListener('devicechange', refresh)
    return () => {
      mounted = false
      media?.removeEventListener('devicechange', refresh)
      requestVersion.current += 1
      streamRef.current?.getTracks().forEach(track => track.stop())
      streamRef.current = null
    }
  }, [])

  function updateJetsonUrl(url: string) {
    setJetsonUrl(url)
    window.localStorage.setItem(JETSON_URL_KEY, url)
  }

  // Klasskontroll: dashboarden pratar direkt med Nano:ns /classes-ändepunkt.
  const jetsonBase = jetsonUrl.replace(/\/stream\/?$/, '')
  const [classState, setClassState] = useState<{ all: string[]; enabled: string[] } | null>(null)
  const [classError, setClassError] = useState('')

  useEffect(() => {
    let active = true
    setClassState(null)
    fetch(jetsonBase + '/classes')
      .then(res => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
      .then((data: { all: string[]; enabled: string[] }) => {
        if (active) { setClassState(data); setClassError('') }
      })
      .catch(() => {
        if (active) { setClassState(null); setClassError('Kunde inte nå Jetson. Kontrollera att main.py körs och att adressen är rätt (Adminläge).') }
      })
    return () => { active = false }
  }, [jetsonBase])

  async function toggleClass(name: string) {
    if (!classState) return
    const willEnable = !classState.enabled.includes(name)
    const next = classState.all.filter(c => (c === name ? willEnable : classState.enabled.includes(c)))
    try {
      const res = await fetch(jetsonBase + '/classes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: next }),
      })
      if (!res.ok) throw new Error(String(res.status))
      setClassState(await res.json())
      setClassError('')
    } catch {
      setClassError('Kunde inte ändra klasser på Jetson.')
    }
  }

  function stopCamera() {
    requestVersion.current += 1
    streamRef.current?.getTracks().forEach(track => track.stop())
    streamRef.current = null
    setCamera(idleCamera)
  }

  async function startCamera(selected = deviceId) {
    if (!navigator.mediaDevices?.getUserMedia) {
      setCamera({ ...idleCamera, error: 'Kamera är inte tillgänglig här. Kontrollera att sidan körs via HTTPS och att kamera stöds i webbläsaren.' })
      return
    }
    const version = ++requestVersion.current
    streamRef.current?.getTracks().forEach(track => track.stop())
    streamRef.current = null
    setCamera({ ...idleCamera, pending: true })
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: selected ? { deviceId: { exact: selected } } : true, audio: false })
      if (version !== requestVersion.current) {
        stream.getTracks().forEach(track => track.stop())
        return
      }
      streamRef.current = stream
      for (const track of stream.getVideoTracks()) {
        const updateSignal = () => {
          if (streamRef.current === stream) setCamera(current => ({ ...current, interrupted: track.muted }))
        }
        track.addEventListener('mute', updateSignal)
        track.addEventListener('unmute', updateSignal)
        track.addEventListener('ended', () => {
          if (streamRef.current !== stream) return
          stopCamera()
          setCamera({ ...idleCamera, error: 'Kameran kopplades från. Starta livebilden igen när kameran är tillgänglig.' })
        }, { once: true })
      }
      setCamera({ ...idleCamera, stream, interrupted: stream.getVideoTracks()[0]?.muted ?? false })
      void navigator.mediaDevices.enumerateDevices().then(items => {
        if (version === requestVersion.current) setDevices(items.filter(device => device.kind === 'videoinput' && device.deviceId !== ''))
      }).catch(() => {})
    } catch (error) {
      if (version !== requestVersion.current) return
      const name = error instanceof DOMException ? error.name : ''
      setCamera({ ...idleCamera, error: name === 'NotAllowedError'
        ? 'Kameraåtkomst nekades eller är blockerad i förhandsvisningen. Kontrollera webbläsarens kamerabehörighet. Om förhandsvisningen blockerar kameran, prova att öppna appen direkt.'
        : name === 'NotFoundError' || name === 'OverconstrainedError' ? 'Kameran hittades inte. Anslut den igen eller välj en annan videokälla i Adminläge.'
          : 'Kameran kunde inte startas. Kontrollera om den används av en annan app och försök igen.' })
    }
  }

  // The whole app is dark green; `presentation` only drives layout differences
  // (metric count, list vs table, chart window) between the views.
  const presentation = view === 'presentation'
  const [started] = useState(Date.now)
  const [minute, setMinute] = useState(started)
  useEffect(() => {
    const timer = window.setInterval(() => setMinute(Date.now()), 15_000)
    return () => window.clearInterval(timer)
  }, [])

  const [events, setEvents] = useState<Event[]>([])

  // Hämta events och status från servern varannan sekund
  useEffect(() => {
    let active = true

    async function fetchServerData() {
      try {
        const [eventsRes, statusRes] = await Promise.all([
          fetch(API_EVENTS),
          fetch(API_STATUS),
        ])

        if (!eventsRes.ok && !statusRes.ok) {
          if (active) setConnected(false)
          return
        }

        if (active) setConnected(true)

        if (eventsRes.ok) {
          const data = await eventsRes.json()
          const list: ServerEvent[] = Array.isArray(data) ? data : (data.events ?? [])
          if (active) {
            setEvents(list.map(mapServerEvent).sort((a, b) => b.at - a.at))
          }
        }

        if (statusRes.ok) {
          const statusData: ServerStatusResponse = await statusRes.json()
          if (active) {
            if (typeof statusData.alarm_enabled === 'boolean') {
              setAlarmOn(statusData.alarm_enabled)
            }
            if (typeof statusData.alert === 'boolean') {
              setServerAlert(statusData.alert)
            }
            setCountInRoom(extractPersonCount(statusData.status))
          }
        }
      } catch {
        if (active) setConnected(false)
      }
    }

    void fetchServerData()
    const interval = window.setInterval(() => void fetchServerData(), 2000)
    return () => {
      active = false
      window.clearInterval(interval)
    }
  }, [])

  async function handleToggleAlarm() {
    const nextState = !alarmOn
    setAlarmOn(nextState)
    try {
      const res = await fetch(API_ALARM, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: nextState }),
      })
      if (!res.ok) setAlarmOn(!nextState)
    } catch (err) {
      console.error('Kunde inte uppdatera larmstatus på servern:', err)
      setAlarmOn(!nextState)
    }
  }

  async function handleClearLogs() {
    setEvents([])
    setActiveOnly(false)
    setAnnouncement('')
    try {
      await fetch(API_CLEAR, { method: 'POST' })
    } catch (err) {
      console.error('Kunde inte rensa loggarna på servern:', err)
    }
  }

  const [announcement, setAnnouncement] = useState('')
  const [span, setSpan] = useState(24)
  const [kind, setKind] = useState('')
  const [area, setArea] = useState('')
  const [activeOnly, setActiveOnly] = useState(false)
  const now = events.length ? Math.max(minute, events[0].at + 1) : minute
  const recent = events.filter(event => now - event.at < 24 * hour)
  const active = events.filter(event => event.status === 'Granska')
  const areaOptions = Array.from(new Set([...defaultAreas, ...events.map(event => event.area)]))
  const filtered = recent.filter(event => (now - event.at) / hour < span && (!kind || event.kind === kind) && (!area || event.area === area) && (!activeOnly || event.status === 'Granska'))
  const visible = presentation ? recent : filtered

  function simulate(scenario: typeof scenarios[number]) {
    if (!cameraOn || !demo) return
    const at = Date.now()
    setEvents(previous => [{ id: previous.length + 1, at, title: scenario.title, kind: scenario.kind, area: defaultAreas[0], status: scenario.status }, ...previous])
    setAnnouncement(`${scenario.title} har lagts till lokalt i vyn.`)
  }

  const panel = 'border-slate-700/80 bg-[#132c21]'
  const muted = 'text-slate-300'
  const divider = 'divide-slate-700/80'
  const control = 'min-h-11 w-full rounded-lg border border-slate-600 bg-[#0d241a] px-3 text-sm font-medium text-slate-100'
  const metrics: { label: string; value: string | number; hint: string; icon: keyof typeof paths }[] = presentation ? [
    { label: 'Personer i rummet', value: countInRoom, hint: 'Live-räknare från Jetson', icon: 'pulse' },
    { label: 'Personhändelser', value: recent.filter(event => event.kind === 'Person').length, hint: 'Registrerade detektioner · 24 h', icon: 'face' },
    { label: 'Mobiler', value: recent.filter(event => (event.object ?? '').toLowerCase().includes('phone')).length, hint: 'Registrerade detektioner · 24 h', icon: 'phone' },
    { label: 'Objekthändelser', value: recent.filter(event => event.kind === 'Objekt').length, hint: 'Ej person · 24 h', icon: 'warning' },
  ] : [
    { label: 'Händelser', value: filtered.length, hint: 'Inom valt urval', icon: 'pulse' },
    { label: 'Personhändelser', value: filtered.filter(event => event.kind === 'Person').length, hint: 'Inom valt urval', icon: 'face' },
    { label: 'Mobiler', value: filtered.filter(event => (event.object ?? '').toLowerCase().includes('phone')).length, hint: 'Inom valt urval', icon: 'phone' },
  ]

  const showObjectWarning = !serverAlert && active.length > 0 && (!presentation || alarmOn)

  return <div className="min-h-dvh bg-[#091e15] text-slate-50">
    <header className="border-b border-slate-800 bg-[#10261c]">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-3 sm:px-8 lg:px-10">
        <div className="flex items-center gap-3">
          <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-emerald-400/15 text-emerald-200"><Icon name="face" /></span>
          <div><div className="font-bold tracking-tight">T4 Övervakning</div><div className={`text-sm ${muted}`}>{connected ? 'Ansluten till server · Live-data' : 'Väntar på serveranslutning...'}</div></div>
        </div>
        <nav aria-label="Välj vy" className="flex max-w-full flex-wrap gap-1 rounded-xl border border-slate-700/80 bg-[#091e15] p-1">
          {([{ value: 'presentation', label: 'Presentationsvy', icon: 'screen' }, { value: 'analysis', label: 'Analysvy', icon: 'chart' }, { value: 'admin', label: 'Adminläge', icon: 'settings' }] as const).map(item =>
            <button key={item.value} type="button" aria-pressed={view === item.value} onClick={() => setView(item.value)} className={`flex min-h-11 cursor-pointer items-center gap-2 rounded-lg px-3 text-sm font-semibold sm:px-4 ${view === item.value ? 'bg-slate-800 text-white' : muted}`}>
              <Icon name={item.icon} size={16} />{item.label}
            </button>)}
        </nav>
      </div>
    </header>

    <main className="mx-auto max-w-[1600px] space-y-5 px-4 py-7 sm:px-8 sm:py-9 lg:px-10">
      {view === 'admin' ? <AdminPanel cameraOn={cameraOn} camera={camera} devices={devices} deviceId={deviceId} jetsonUrl={jetsonUrl} onJetsonUrl={updateJetsonUrl} classState={classState} classError={classError} onToggleClass={name => void toggleClass(name)} onDevice={id => {
        setDeviceId(id)
        if (cameraOn && camera.stream) void startCamera(id)
        else setCamera(idleCamera)
      }} demo={demo} onDemo={() => setDemo(value => !value)} alarmOn={alarmOn} onAlarm={() => void handleToggleAlarm()} total={events.length} onStart={() => void startCamera()} onToggle={() => {
        setCameraOn(!cameraOn)
        if (cameraOn) stopCamera()
        else void startCamera()
      }} onClear={() => void handleClearLogs()} /> : <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-2 text-sm font-bold tracking-[0.16em] uppercase text-emerald-300">{presentation ? '01 / Storskärm' : '02 / Analysvy'}</p>
          <h1 className="text-[clamp(1.9rem,4vw,3.5rem)] leading-tight font-bold tracking-[-0.045em]">{presentation ? 'T4 · Lägesöversikt' : 'Kamera & detektioner'}</h1>
          <p className={`mt-2 text-base ${muted}`}>{presentation ? 'Statistik, varningar och senaste händelser. Ingen kamerabild visas på storskärmen.' : 'Granska kamerabild, detektionsrutor och händelser.'}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <p className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm ${panel} ${muted}`}><Icon name="pulse" size={16} /> {connected ? 'Server ansluten' : 'Ej ansluten'}</p>
          <p className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-sm tabular-nums ${panel} ${muted}`}><Icon name="clock" size={16} /> Kl. {clock.format(now)}</p>
        </div>
      </div>

      {view !== 'presentation' && <>
        {demo && <div role="group" aria-label="Bildkälla i analysvyn" className="flex flex-wrap gap-2">
          {([{ value: 'example', label: 'Exempel med detektionsrutor' }, { value: 'camera', label: 'Lokal livekamera' }, { value: 'jetson', label: 'Jetson-kamera' }] as const).map(source =>
            <button key={source.value} type="button" aria-pressed={analysisFeed === source.value} onClick={() => {
              setAnalysisFeed(source.value)
              if (source.value === 'jetson' && camera.stream) stopCamera()
            }} className={`min-h-11 cursor-pointer rounded-lg border px-4 text-sm font-semibold ${analysisFeed === source.value ? 'border-emerald-400 bg-emerald-400 text-emerald-950' : 'border-slate-600 bg-[#132c21] text-slate-200 hover:bg-slate-800'}`}>{source.label}</button>)}
        </div>}
        {demo && analysisFeed === 'example' ? <DetectionExample onSimulate={simulate} canSimulate={cameraOn} announcement={announcement} /> :
          analysisFeed === 'jetson' ? <JetsonFeed url={jetsonUrl} /> :
          <div className="text-slate-50"><CameraPreview enabled={cameraOn} camera={camera} onStart={() => void startCamera()} onStop={stopCamera} /></div>}
      </>}

      {!demo ? <section className={`rounded-xl border p-5 ${panel}`} aria-labelledby="offline-heading">
        <h2 id="offline-heading" className="text-xl font-bold">Händelsevisning avstängd</h2>
        <p className={`mt-1 text-sm ${muted}`}>Slå på händelsevisningen i Adminläge för att visa logg, graf och räknare.</p>
        <button type="button" onClick={() => setView('admin')} className="mt-3 min-h-11 cursor-pointer rounded-lg border border-slate-600 px-3 text-sm font-semibold hover:bg-slate-800">Öppna Adminläge</button>
      </section> : <>
      <section aria-label="Larm och varningar" className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 sm:px-5 ${
        serverAlert
          ? 'border-red-500/80 bg-red-950/80 text-red-100'
          : showObjectWarning
            ? 'border-amber-600/60 bg-[#2a211c] text-amber-100'
            : panel
      }`}>
        <div className="flex items-center gap-3">
          <span className={`grid size-10 shrink-0 place-items-center rounded-lg ${
            serverAlert
              ? 'bg-red-500/20 text-red-300'
              : showObjectWarning
                ? 'bg-amber-400/15 text-amber-300'
                : 'bg-slate-800 text-slate-200'
          }`}><Icon name={serverAlert || showObjectWarning ? 'warning' : 'list'} /></span>
          <div>
            <h2 className="font-bold sm:text-xl">
              {serverAlert
                ? `LARM AKTIVT · ${countInRoom} ${countInRoom === 1 ? 'person' : 'personer'} i rummet`
                : presentation && !alarmOn
                  ? 'Larm avstängt'
                  : active.length
                    ? `${presentation ? 'Varning' : 'För granskning'} · ${active.length} objekthändelser`
                    : 'Inga aktiva larm'}
            </h2>
            <p className="mt-0.5 text-sm">
              {serverAlert
                ? 'Larmet är påslaget och en person har detekterats. Stäng av larmet i Adminläge vid behov.'
                : presentation && !alarmOn
                  ? 'Händelser loggas fortfarande. Slå på larmet i Adminläge för att aktivera personvarning.'
                  : active.length
                    ? presentation ? `${active[0].title} · ${active[0].area} · ${clock.format(active[0].at)}` : 'Antalet gäller hela loggen, oavsett filter.'
                    : 'Allt ser lugnt ut. Inga händelser väntar på granskning.'}
            </p>
          </div>
        </div>
        {view !== 'presentation' && active.length > 0 && <button type="button" aria-pressed={activeOnly} onClick={() => {
          if (!activeOnly) { setKind(''); setArea(''); setSpan(24) }
          setActiveOnly(!activeOnly)
        }} className="min-h-11 cursor-pointer rounded-lg border border-amber-600 px-3 text-sm font-bold text-amber-200 hover:bg-amber-900/40">{activeOnly ? 'Visa alla händelser' : 'Visa händelser för granskning'}</button>}
      </section>

      {view !== 'presentation' && <div className="grid gap-3 sm:grid-cols-3">
        <label className="grid gap-1 text-sm font-semibold">Tidsperiod<select className={control} value={span} onChange={event => setSpan(Number(event.target.value))}><option value={24}>Senaste 24 timmarna</option><option value={12}>Senaste 12 timmarna</option></select></label>
        <label className="grid gap-1 text-sm font-semibold">Händelsetyp<select className={control} value={kind} onChange={event => setKind(event.target.value)}><option value="">Alla typer</option>{kinds.map(item => <option key={item}>{item}</option>)}</select></label>
        <label className="grid gap-1 text-sm font-semibold">Enhet / Område<select className={control} value={area} onChange={event => setArea(event.target.value)}><option value="">Alla områden</option>{areaOptions.map(item => <option key={item}>{item}</option>)}</select></label>
      </div>}

      <section aria-label="Räknare" className={`grid gap-3 sm:gap-4 ${presentation ? 'sm:grid-cols-2 lg:grid-cols-4' : 'sm:grid-cols-3'}`}>
        {metrics.map((metric, index) => <article key={metric.label} className={`rounded-xl border p-4 sm:p-5 ${panel}`}>
          <div className="flex items-center justify-between gap-2">
            <h2 className={`text-base font-semibold ${muted}`}>{metric.label}</h2>
            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-slate-800 text-emerald-200"><Icon name={metric.icon} size={18} /></span>
          </div>
          <p className={`mt-2 font-bold tracking-[-0.055em] tabular-nums ${presentation ? 'text-[clamp(2.8rem,5vw,5rem)] leading-none' : 'text-4xl'} ${presentation && index === 3 ? 'text-amber-300' : ''}`}>{metric.value}</p>
          <p className={`mt-3 text-sm ${muted}`}>{metric.hint}</p>
        </article>)}
      </section>

      <div className={`grid gap-4 ${presentation ? 'lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]' : ''}`}>
        <section className={`min-w-0 rounded-xl border p-4 sm:p-5 ${panel}`}>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div><h2 className="text-xl font-bold tracking-tight">Händelser över tid</h2><p className={`mt-1 text-sm ${muted}`}>Senaste {presentation ? 24 : span} timmarna</p></div>
            <span className={`flex items-center gap-2 text-sm ${muted}`}><span aria-hidden="true" className="size-2.5 rounded-sm bg-emerald-500" />Händelser</span>
          </div>
          <div className={muted}><Chart events={visible} now={now} span={presentation ? 24 : span} /></div>
        </section>

        <section className={`min-w-0 rounded-xl border p-4 sm:p-5 ${panel}`}>
          <div className="flex items-start justify-between gap-3">
            <div><h2 className="text-xl font-bold tracking-tight">{presentation ? 'Senaste händelser' : 'Händelselogg'}</h2><p className={`mt-1 text-sm ${muted}`}>{presentation ? 'De fyra senaste i loggen' : `${visible.length} händelser i aktuellt urval`}</p></div>
            <span className={muted}><Icon name="list" /></span>
          </div>
          {!visible.length ? <p className="mt-4 rounded-lg bg-slate-800 px-4 py-3 text-sm text-slate-200">{events.length ? 'Inga händelser matchar urvalet.' : 'Loggen är tom.'}</p> : presentation ? <ul className={`mt-3 divide-y ${divider}`}>
            {visible.slice(0, 4).map(event => <li key={event.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
              <time className={`text-sm font-medium tabular-nums ${muted}`} dateTime={new Date(event.at).toISOString()}>{clock.format(event.at)}</time>
              <div className="min-w-0 flex-1"><p className="text-base font-semibold">{event.title}</p><p className={`text-sm ${muted}`}>{event.area}</p></div>
              <StatusLabel status={event.status} dark />
            </li>)}
          </ul> : <table className="mt-4 w-full table-fixed text-left text-sm">
            <thead className="border-b border-slate-700/80 text-slate-400"><tr><th className="w-[16%] py-2 pr-2">Tid</th><th className="w-[35%] py-2 pr-2">Händelse</th><th className="w-[23%] py-2 pr-2">Enhet / Område</th><th className="py-2">Status</th></tr></thead>
            <tbody className={`divide-y ${divider}`}>{visible.map(event => <tr key={event.id}>
              <td className="py-2.5 pr-2 tabular-nums"><time dateTime={new Date(event.at).toISOString()}>{clock.format(event.at)}</time></td><td className="py-2.5 pr-2 font-semibold [overflow-wrap:anywhere]">{event.title}</td><td className={`py-2.5 [overflow-wrap:anywhere] ${muted}`}>{event.area}</td><td className="py-2.5"><StatusLabel status={event.status} dark /></td>
            </tr>)}</tbody>
          </table>}
        </section>
      </div>
      </>}
      </>}
      <footer className={`text-sm ${muted}`}>T4 Övervakningssystem · {connected ? 'Kopplad mot server.' : 'Ingen kontakt med servern.'}</footer>
    </main>
  </div>
}