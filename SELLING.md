# Selling this to local businesses in India

This product turns a restaurant, café or dhaba’s **existing CCTV** into a floor manager: table states, waiter alerts, weekly numbers, and an AI layer that suggests (or auto-sends) the next action. Video stays on the shop PC. Only counts and events are stored.

Use this note on sales visits. Prices are suggestions in INR, exclusive of GST, for a single outlet.

## Who to sell to first

1. Family restaurants and dhabas with 6–20 tables and 1–4 existing cameras.
2. Cafés where the owner is also on the floor and misses slow tables at lunch.
3. Small QSR / cloud-kitchen dine-in counters.

Shops (kirana, apparel) can follow later: same cameras, different zones (billing counter, trial room queue). Keep the first 10 installs in food service so the playbook stays tight.

## Suggested pricing (INR)

| Plan | What’s included | Price |
|---|---|---|
| **Pilot (14 days)** | Simulator or 1 camera, dashboard, alerts, AI suggest-only | Free |
| **Starter** | 1–2 cameras, live floor, staff phone alerts, weekly PDF, AI suggest-only, owner chat | **₹2,499 / month** or **₹24,999 / year** |
| **Pro** | Up to 4 cameras, auto-act AI, daily Hindi/English summary on WhatsApp/Telegram, on-site zone drawing | **₹4,499 / month** or **₹44,999 / year** |
| **Multi-outlet** | Hub dashboard for 3+ shops | **₹1,499 / extra outlet / month** after the first Pro |

**One-time setup:** ₹4,999–₹9,999 depending on camera count and whether you draw zones on site.

**Hardware (if they have no PC):** mini-PC ₹25,000–₹40,000, billed at cost + 10%. Prefer their existing DVR + a shop PC.

**LLM cost:** Gemini / Sarvam usage is typically a few hundred rupees a month at this volume. Either include it in Pro or bill at cost. The app still runs with **no key** (rule-based fallback).

Do not discount below ₹1,999/month on Starter — support calls will eat the margin.

## Demo script (12 minutes)

Do this on a laptop with `./run_simulator.sh`. No camera required.

1. **Open Live Operations.** “Yeh aapke CCTV se table free / occupied / dirty dikhata hai. Naya hardware nahi.”
2. Wait for a **5-minute service alert** (simulator delays some waiter visits). Show the staff mobile page `/#/staff` and the Acknowledge button.
3. Open **AI Floor Manager**. Read one decision aloud, including the *reasoning* line. Toggle nothing yet. “Yeh sochta hai: kaunsi table pe waiter bhejna hai, walk-in ko kitna wait bolna hai.”
4. In the owner chat type: `aaj lunch kaisa gaya?` then `which table had the slowest service this week?`
5. Open **Settings → AI floor manager**. Show **Suggest only** vs **Auto-act**. Leave it on Suggest for the pilot.
6. Tap **Write & send now** on the daily summary. Show the Hindi + English text. “Roz raat yeh WhatsApp pe aa sakta hai.”
7. Close with privacy: “Video dukaan se bahar nahi jaata. Model ko sirf count aur alert jaate hain.”
8. Ask for a 14-day pilot on **one camera** they already have.

If the owner only speaks Hindi, switch the header language to हि and keep the chat in Hindi.

## Setup checklist (client site)

- [ ] Written consent from the owner; CCTV/AI signage at the entrance.
- [ ] Confirm DVR/NVR has RTSP. Create a **read-only** camera user. Prefer the sub-stream (~720p).
- [ ] Test the RTSP URL in VLC before installing.
- [ ] Mini-PC or shop PC on the same LAN as the DVR. Python 3.10+ or Docker.
- [ ] Copy `.env.example` → `.env`. Set `VIDEO_SOURCE` or `CAMERAS`, `RESTAURANT_NAME`, `RESTAURANT_TZ=Asia/Kolkata`, `ADMIN_PASSWORD`.
- [ ] Optional: `GEMINI_API_KEY` (default LLM). Optional: `SARVAM_API_KEY` for Hindi chat / voice.
- [ ] Optional alerts: `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, or `ALERT_WEBHOOK_URL` pointing at n8n → WhatsApp.
- [ ] Draw table zones (Settings → Table zones). Set seats and section.
- [ ] If staff wear a distinct uniform, calibrate colour (`/api/calibrate/uniform`).
- [ ] Complete the onboarding form (name, type, language, staff contacts).
- [ ] Keep AI on **Suggest only** for the first week. Switch to Auto-act only after the owner trusts the decisions.
- [ ] Leave `privacy_send_frames` **off**.
- [ ] Show the owner the staff PWA on their phone (Add to Home Screen, HTTPS or LAN).
- [ ] Run one weekly report and one daily summary before you leave.
- [ ] Write down who to call when a camera goes offline.

## What you should not promise

- Face recognition or identifying guests.
- Perfect counts when people overlap for a long time.
- That the AI replaces a floor captain. It watches timers and alerts; staff still serve.
