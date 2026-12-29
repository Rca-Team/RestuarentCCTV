import React, { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { useI18n } from '../i18n.jsx'
import Icon from './Icon.jsx'

const HINTS = ['aaj lunch kaisa gaya?', 'which table had the slowest service this week?', 'आज कितने मेहमान आए?']

export default function OwnerChat() {
  const { t } = useI18n()
  const [msgs, setMsgs] = useState([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const list = useRef(null)

  useEffect(() => {
    api('/api/ai/chat').then((rows) => setMsgs(rows || [])).catch(() => {})
  }, [])
  useEffect(() => {
    // Scroll only the chat list. scrollIntoView also moves the page and hides the AI decisions panel.
    const el = list.current
    if (el) el.scrollTop = el.scrollHeight
  }, [msgs, busy])

  const send = async (q) => {
    const message = (q ?? text).trim()
    if (!message || busy) return
    setText('')
    setErr('')
    setBusy(true)
    setMsgs((m) => [...m, { role: 'owner', text: message }])
    try {
      const r = await api('/api/ai/chat', { method: 'POST', body: { message } })
      setMsgs((m) => [...m, { role: 'assistant', text: r.answer, provider: r.provider, language: r.language }])
    } catch (e) {
      setErr(e.message)
    }
    setBusy(false)
  }

  return (
    <div className="flex h-full min-h-[420px] flex-col rounded-xl border border-slate-800 bg-slate-900/70">
      <div className="border-b border-slate-800 px-4 py-3">
        <h3 className="text-sm font-bold tracking-[0.2em]">{t('chat.title')}</h3>
        <p className="text-[11px] text-slate-500">{t('chat.sub')}</p>
      </div>
      <div ref={list} className="flex-1 space-y-2 overflow-y-auto px-4 py-3">
        {msgs.length === 0 && <p className="py-8 text-center text-sm text-slate-500">{t('chat.empty')}</p>}
        {msgs.map((m, i) => (
          <div key={m.id || i} className={`flex ${m.role === 'owner' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[85%] rounded-2xl px-3 py-2 text-sm ${m.role === 'owner' ? 'bg-sky-600 text-white' : 'bg-slate-800 text-slate-100'}`}>
              <p className="whitespace-pre-wrap">{m.text}</p>
              {m.provider && <p className="mt-1 text-[10px] opacity-70">{m.provider} · {m.language}</p>}
            </div>
          </div>
        ))}
        {busy && <p className="text-xs text-slate-500">{t('ai.thinking')}</p>}
      </div>
      <div className="flex flex-wrap gap-1.5 px-4 pb-2">
        {HINTS.map((h) => (
          <button key={h} onClick={() => send(h)} className="rounded-full bg-slate-800 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-700">{h}</button>
        ))}
      </div>
      {err && <p className="px-4 text-xs text-red-300">{err}</p>}
      <form
        className="flex gap-2 border-t border-slate-800 p-3"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t('chat.placeholder')}
          className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm outline-none focus:border-sky-500"
        />
        <button type="submit" disabled={busy} className="rounded-lg bg-sky-600 px-3 py-2 text-white hover:bg-sky-500 disabled:opacity-50" aria-label={t('chat.send')}>
          <Icon id="send" className="h-4 w-4" />
        </button>
      </form>
    </div>
  )
}
