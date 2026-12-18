# Commercial SaaS Upgrade Blueprint (Back Pocket)

When you're ready to turn `job-apply-agent-v2` into a paid public SaaS product (e.g., **\$19–\$29/mo Pro plan**), here is the exact upgrade path:

## 1. Monetization Model
- **Free Tier:** Unlimited job discovery + clean descriptions + **5 free tailored 1-page PDF resumes / month** (already enforced via `FREE_TAILOR_LIMIT` and `users.tailor_count`!).
- **Pro Tier (\$19–\$29/mo):** Unlimited tailored 1-page PDF resumes & cover letters, daily automated email digests of top new matches (Vercel Schedules), custom company lists, and optional Chrome Extension for 1-click form pre-fill.

## 2. Production Commercial Stack (When Scaling Past Beta)
1. **Authentication:** Upgrade from email/password to **Clerk** (Google/LinkedIn 1-click sign-in, magic links, forgot-password flows, bot protection).
2. **Billing:** Add **Stripe Checkout** + **Stripe Customer Portal** + webhook (`/api/stripe/webhook`) that flips `users.plan` from `'free'` to `'pro'` automatically.
3. **Frontend Polish:** Migrate the HTML dashboard to **Next.js App Router** (marketing landing page, interactive pricing table, SEO blog pages, and dashboard) while keeping the Python/Gemini tailoring API or porting it to Vercel AI SDK.
4. **Daily Job Alerts:** Add a **Vercel Schedule** (cron) that runs discovery every morning at 8 AM ET and emails each Pro user their top 5 newly matched roles (80+ score).
5. **Browser Auto-Fill as a Product:** Package the local Playwright form-filler logic into a **Chrome Extension** so paying users don't have to install Python locally to auto-fill Greenhouse/Ashby/Lever forms.
