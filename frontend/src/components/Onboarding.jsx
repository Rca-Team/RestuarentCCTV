import React, { useState } from 'react'
import { api } from '../api.js'
import { useI18n } from '../i18n.jsx'

const inputCls = 'mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm outline-none focus:border-sky-500'

export default function Onboarding({ onDone }) {
  const { t } = useI18n()
  const [step, setStep] = useState(0)
  const [form, setForm] = useState({
    restaurant_name: '',
    business_type: 'restaurant',
    language: 'hinglish',
    staff_contacts: '',
    cameras: '1',
    timezone: 'Asia/Kolkata',
  })
  const [err, setErr] = useState('')
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))

  const finish = async (skip = false) => {
    setErr('')
    try {
      await api('/api/onboarding', {
        method: 'POST',
        body: skip
          ? { restaurant_name: form.restaurant_name || 'My Restaurant', language: form.language }
          : { ...form, staff_contacts: form.staff_contacts },
      })
      onDone()
    } catch (e) {
      setErr(e.message)
    }
  }

  return (
    <div className="fixed inset-0 z-[60] grid place-items-center bg-black/70 p-4">
      <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-xl">
        <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-500">{t('onb.kicker')}</p>
        <h2 className="mt-1 text-xl font-bold">{t('onb.title')}</h2>
        <p className="mt-1 text-sm text-slate-400">{t('onb.sub')}</p>

        {step === 0 && (
          <div className="mt-5 space-y-3">
            <label className="block text-xs text-slate-300">{t('onb.name')}
              <input className={inputCls} value={form.restaurant_name} onChange={(e) => set('restaurant_name', e.target.value)} placeholder="Sharma Family Dhaba" />
            </label>
            <label className="block text-xs text-slate-300">{t('onb.type')}
              <select className={inputCls} value={form.business_type} onChange={(e) => set('business_type', e.target.value)}>
                <option value="restaurant">{t('onb.restaurant')}</option>
                <option value="cafe">{t('onb.cafe')}</option>
                <option value="dhaba">{t('onb.dhaba')}</option>
                <option value="shop">{t('onb.shop')}</option>
              </select>
            </label>
            <label className="block text-xs text-slate-300">{t('onb.lang')}
              <select className={inputCls} value={form.language} onChange={(e) => set('language', e.target.value)}>
                <option value="hinglish">Hinglish</option>
                <option value="hi">हिन्दी</option>
                <option value="en">English</option>
              </select>
            </label>
          </div>
        )}

        {step === 1 && (
          <div className="mt-5 space-y-3">
            <label className="block text-xs text-slate-300">{t('onb.cameras')}
              <input className={inputCls} value={form.cameras} onChange={(e) => set('cameras', e.target.value)} />
            </label>
            <label className="block text-xs text-slate-300">{t('onb.staff')}
              <input className={inputCls} value={form.staff_contacts} onChange={(e) => set('staff_contacts', e.target.value)} placeholder="Ravi 98xxxxxxx, Priya" />
            </label>
            <label className="block text-xs text-slate-300">{t('onb.tz')}
              <input className={inputCls} value={form.timezone} onChange={(e) => set('timezone', e.target.value)} />
            </label>
            <p className="text-[11px] text-slate-500">{t('onb.privacy')}</p>
          </div>
        )}

        {err && <p className="mt-3 text-xs text-red-300">{err}</p>}
        <div className="mt-6 flex items-center justify-between gap-2">
          <button onClick={() => finish(true)} className="text-xs text-slate-500 hover:text-slate-300">{t('onb.skip')}</button>
          <div className="flex gap-2">
            {step > 0 && <button onClick={() => setStep(0)} className="rounded-lg bg-slate-800 px-4 py-2 text-sm">{t('onb.back')}</button>}
            {step === 0 ? (
              <button onClick={() => setStep(1)} className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white">{t('onb.next')}</button>
            ) : (
              <button onClick={() => finish(false)} className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white">{t('onb.done')}</button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
