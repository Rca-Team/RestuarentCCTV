import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { useAuth } from '../AuthContext.jsx'
import { useI18n } from '../i18n.jsx'
import Icon from './Icon.jsx'

const PRI = {
  critical: 'bg-red-500/20 text-red-300',
  high: 'bg-amber-500/20 text-amber-300',
  medium: 'bg-sky-500/15 text-sky-300',
  low: 'bg-slate-700/50 text-slate-400',
}

export default function AiPanel({ live, compact = false }) {
  const { t } = useI18n()
  const { can } = useAuth()
  const [hist, setHist] = useState([])
  const [busy, setBusy] = useState(false)
  const view = live || {}
  const decisions = view.decisions || []
  const floor = view.live

  const load = () => api('/api/ai/decisions').then((r) => setHist(r.history || [])).catch(() => {})
  useEffect(() => {
    load()
    const i = setInterval(load, 8000)
    return () => clearInterval(i)
  }, [])

  const run = async () => {
    setBusy(true)
    try {
      await api('/api/ai/reason', { method: 'POST', body: {} })
      await load()
    } catch {
      /* ignore */
    }
    setBusy(false)
  }

  const rows = (decisions.length ? decisions : hist).slice(0, compact ? 4 : 12)

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
        <div>
          <h3 className="text-sm font-bold tracking-[0.2em]">{t('ai.title')}</h3>
          <p className="text-[11px] text-slate-500">
            {floor
              ? t('ai.liveFloor', {
                  occ: floor.tables_occupied,
                  total: floor.tables_total,
                  guests: floor.seated_guests,
                  dirty: floor.needs_cleaning,
                })
              : (view.summary || t('ai.waiting'))}
            {' · '}
            {view.provider === 'fallback' || !view.provider ? t('ai.fallback') : view.provider}
            {' · '}
            {view.mode === 'auto' ? t('ai.auto') : t('ai.suggest')}
          </p>
          {view.summary && (
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              {t('ai.lastNote')}: {view.summary}
            </p>
          )}
        </div>
        {can('manager') && (
          <button onClick={run} disabled={busy} className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold hover:bg-slate-700 disabled:opacity-50">
            {busy ? t('ai.thinking') : t('ai.run')}
          </button>
        )}
      </div>
      <ul className={`divide-y divide-slate-800 overflow-y-auto ${compact ? 'max-h-[280px]' : 'max-h-[520px]'}`}>
        {rows.length === 0 && <li className="px-4 py-8 text-center text-sm text-slate-500">{t('ai.empty')}</li>}
        {rows.map((d, i) => (
          <li key={d.id || i} className="px-4 py-3">
            <div className="flex items-start justify-between gap-2">
              <p className="text-sm font-semibold">{d.title}</p>
              <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${PRI[d.priority] || PRI.medium}`}>{d.priority}</span>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">{d.reasoning}</p>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
              {d.table_id && <span className="rounded bg-slate-800 px-1.5 py-0.5">{d.table_id}</span>}
              <span>{d.kind}</span>
              {d.mode && <span>{d.mode === 'auto' ? t('ai.acted') : t('ai.suggested')}</span>}
            </p>
          </li>
        ))}
      </ul>
      {!compact && (
        <p className="flex items-center gap-1.5 border-t border-slate-800 px-4 py-2 text-[11px] text-slate-500">
          <Icon id="check" className="h-3.5 w-3.5" />
          {t('ai.privacy')}
        </p>
      )}
    </div>
  )
}
