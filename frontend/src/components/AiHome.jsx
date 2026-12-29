import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useI18n } from '../i18n.jsx'
import AiPanel from './AiPanel.jsx'
import OwnerChat from './OwnerChat.jsx'

export default function AiHome({ live }) {
  const { t } = useI18n()
  const [summary, setSummary] = useState(null)
  const [msg, setMsg] = useState('')

  useEffect(() => {
    api('/api/ai/summary').then(setSummary).catch(() => {})
  }, [])

  const send = async () => {
    try {
      const r = await api('/api/ai/summary/send', { method: 'POST', body: {} })
      setSummary(r)
      setMsg(r.delivered ? t('ai.summarySent') : t('ai.summaryStored'))
    } catch (e) {
      setMsg(e.message)
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-12">
        <div className="xl:col-span-7"><AiPanel live={live} /></div>
        <div className="xl:col-span-5"><OwnerChat /></div>
      </div>
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold tracking-wide">{t('ai.daily')}</h3>
          <button onClick={send} className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold hover:bg-slate-700">{t('ai.sendSummary')}</button>
        </div>
        {summary?.text ? (
          <pre className="whitespace-pre-wrap text-sm text-slate-300">{summary.text}</pre>
        ) : (
          <p className="text-sm text-slate-500">{t('ai.noSummary')}</p>
        )}
        {msg && <p className="mt-2 text-xs text-slate-400">{msg}</p>}
        <p className="mt-3 text-[11px] text-slate-500">{t('ai.whatsapp')}</p>
      </section>
    </div>
  )
}
