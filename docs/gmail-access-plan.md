# Gmail Access Plan (M0 -> M6B Gate Review)

Date opened: 2026-11-26 (M0) · Last reviewed: **2026-11-29 (M6B Gate)** · Status: **Approved — Option A (BYO OAuth client, `gmail.readonly`, loopback PKCE, OS keyring)**

Legend: **[V]** verified in Google documentation fetched on 2026-11-26 · **[I]** inference from verified text, to be confirmed with Google · **[U]** unverified (third-party or memory); confirm before relying on it.

## 1. Summary and recommendation

- Use the **official Gmail API** (HTTPS, OAuth 2.0). No browser automation, no scraping.
- The scope that downloads attachments is **`gmail.readonly`, a *restricted* scope [V]**. Narrower Gmail scopes cannot fetch attachment bytes (section 3).
- Google's heaviest requirement, the annual third-party security assessment (CASA), is triggered when restricted data is accessed **"from or through a third-party server" [V]**. Our app runs on the customer's PC and we operate no server, so there is a credible argument it does not apply. **This is [I]: only Google can confirm it, during verification.**
- A public release to arbitrary Gmail users still needs **restricted-scope OAuth verification [V]** (brand verification, demo video, privacy policy, limited-use compliance). Without it, the app is capped at 100 users with an "unverified app" warning, and in Testing mode refresh tokens expire after 7 days **[V]**. That breaks unattended automation.
- **Recommended path (phased):**
  1. **Development/pilot:** our own Google Cloud project in *Testing* mode, with named test users, accepting weekly re-login.
  2. **First customers:** **bring-your-own OAuth client (BYO)**, with a guided setup wizard in the app. Workspace customers create an *Internal* client, which needs no Google verification **[V]**. Non-Workspace (consumer Gmail) customers use their own project (see 5.2 for token-lifetime caveats).
  3. **Commercial scale:** submit our own OAuth client for restricted-scope verification, once we know from Google whether CASA applies to a local-only app.
  4. **Always available:** manual attachment import (M2) and the watched-folder route (M6A), plus a Drive-sync fallback (section 6.3).

## 2. Official API, not scraping
- Gmail API (REST) with the OAuth 2.0 *installed/desktop app* flow: system browser, **loopback redirect** `http://127.0.0.1:<port>` and **PKCE**. Google states desktop apps are public clients that cannot keep a client secret confidential, so PKCE is mandatory **[V]** ([native-app docs](https://developers.google.com/identity/protocols/oauth2/native-app)).
- The OAuth client secret shipped in a desktop app is not a real secret, so it must not be treated as one, and nothing sensitive may depend on it.
- Tokens go in the OS credential manager (rule in `GEMINI.md`). The access token is short-lived, so unattended runs rely on the refresh token (hence section 5).
- Quota and rate limits: see [Gmail usage limits](https://developers.google.com/workspace/gmail/api/reference/quota); a daily attachment pull for one mailbox is far below any limit. Implement exponential backoff.
- IMAP is not proposed. It would use the same Google scopes (`https://mail.google.com/`, restricted) via OAuth, or app passwords that Workspace admins can disable. It adds nothing, and `GEMINI.md` mandates the Gmail API.

## 3. Scope options [V]
Source: [Choose Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) (updated 2026-09-10).

| Scope | Sensitivity | Can we download attachments? | Verdict |
|---|---|---|---|
| `gmail.labels` | Non-sensitive | No (labels only) | Useless alone |
| `gmail.addons.current.message.*` | Sensitive | Only inside a Gmail add-on UI, not from our desktop app | Not applicable |
| `gmail.send` | Sensitive | No | Not needed |
| `gmail.metadata` | **Restricted** | **No.** Headers and labels, not message bodies or attachment content | Fails the need *and* is restricted anyway |
| **`gmail.readonly`** | **Restricted** | **Yes** (`messages.list/get`, `attachments.get`) | **The minimum scope that works** |
| `gmail.modify`, `gmail.compose`, `gmail.insert` | Restricted | Yes, but over-privileged (can write or delete) | Reject: violates least privilege |
| `https://mail.google.com/` | Restricted | Yes, plus permanent delete | Reject |

**Needed: `https://www.googleapis.com/auth/gmail.readonly` only.** We never modify mail, so the app cannot label or mark mail as processed. Idempotency therefore relies on a local database of message IDs and attachment hashes (already in the rules).

Cloud export (separate authorization, per `GEMINI.md`) uses Sheets/BigQuery scopes. Those are *not* Gmail scopes and are handled in `export-destinations-plan.md`.

## 4. What restricted-scope verification involves
All **[V]** from [Restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification) (updated 2026-11-10), and the [API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy):

1. **Brand verification first** (about 2–3 business days): verified domain in Google Search Console, public home page describing the app, privacy policy on the same domain, correct consent-screen branding.
2. **Declare scopes** in the Cloud Console Data Access page. `gmail.readonly` is classified restricted.
3. **Permitted application type and Limited Use.** Gmail data may be used only to provide or improve visible, user-facing features. Transfers are restricted (the policy lists exceptions). This applies to data derived from the raw data too.
4. **Demo video** (YouTube, unlisted) showing the consent flow, the OAuth client ID in the address bar, and the in-app use of each scope. A written justification of why narrower scopes are insufficient.
5. **Security assessment (CASA, App Defense Alliance)**: required for apps that can access restricted data *from or through a third-party server*; annual; reverification at least every 12 months after the Letter of Assessment; Google says verification "can potentially take several weeks".
6. Reverification is also needed if we add another restricted scope.

### Does the assessment apply to a local-only desktop app?
- The documentation conditions the assessment on server access **[V]**. Our design has no vendor server, with all Gmail data staying on the user's PC. **[I]** This suggests the assessment may be waived or reduced, but verification (items 1–4) would still apply for public distribution.
- Caveats that could pull a server into scope: (a) cloud exports of data derived from Gmail attachments to the user's own Sheets/BigQuery are "transfers" under Limited Use. They are plausibly allowed as a user-visible feature the user approves, but Google reviewers decide; (b) any future crash reporting, licensing server, or sync service that touches Gmail-derived data would count as a third-party server; (c) Google may classify us differently from our reading.
- **Action: ask Google in the verification form (the "What features will you use?" list lets them decide application type) and design so the answer is defensible.** Treat "no CASA" as an assumption until Google confirms it in writing.

### Cost and effort
Google does not charge for OAuth verification **[U, commonly stated]**. Official docs fetched do not give assessment prices. The only figures found are third-party blog/vendor claims, **not verified**: roughly \$500–\$2,000/year for lighter lab-based assessments and more (several thousand dollars upward) for traditional audits, plus remediation time. The [ADA Authorized Labs page](https://appdefensealliance.dev/) lists assessors; obtain real quotes before budgeting.

| Item | Effort (my estimate) | Cash |
|---|---|---|
| Domain, website, privacy policy, consent-screen branding | 1–3 days | domain + hosting (small) |
| Brand verification | 2–3 business days elapsed | none |
| Demo video + written justification | 1–2 days | none |
| Restricted-scope review | "several weeks" elapsed (Google) | none |
| CASA assessment, **if required** | 2–6 weeks elapsed incl. remediation **[U]** | **unknown; get quotes; recurring yearly** |
| Annual re-verification | ~1 week/year | assessor fee, if applicable |

## 5. Development and testing-mode limits

### 5.1 Testing mode [V]
([OAuth 2.0 token expiration docs](https://developers.google.com/identity/protocols/oauth2#expiration), [restricted-scope exceptions](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification#exceptions))
- External app in *Testing* status: **refresh tokens expire after 7 days** (unless only basic profile/email scopes are requested). Gmail scopes are not, so weekly re-authentication.
- Only listed **test users** can authorize; a **user cap** and an unverified "tester warning" screen apply. (The 100 test-user figure is widely quoted; the fetched pages confirm a cap but I did not see the number on them. **[U]** for the exact number.)
- Limit of 100 refresh tokens per Google Account per client ID (oldest are revoked after that) **[V]**.
- Other refresh-token invalidations **[V]**: user revokes access; **the user changes their password and the token has Gmail scopes**; 6 months without use; too many live tokens; time-limited grants expiring; and a Workspace admin restricting the service (`admin_policy_enforced`). A password change breaking unattended import is a real operational case, so re-authentication must be a routine, well-signposted path.
- Verification is **not** required for development/testing/staging projects, and Google recommends separate projects for testing and production **[V]**.

**Implication for M6B and M7:** unattended Gmail import cannot be demonstrated beyond 7 days in Testing mode. M7 must treat "token expired → quarantine with notification → re-authenticate" as a first-class path (already in the Automation principle).

### 5.2 BYO client in production-but-unverified status
- The documented exceptions include **personal use**: an app used by "only a few users, all of whom are known personally to you" may proceed through the unverified-app screen, subject to the user cap **[V]**.
- **[I]** The 7-day expiry is documented for the *Testing* publishing status specifically. A customer's own project set to *In production* (no verification, a single user, warning screen accepted) would not carry that 7-day expiry. This is a documented-by-omission inference. **Must be tested early:** create a throwaway project, set it to In production, authorize, and check whether the refresh token survives more than 7 days. Do this in M6B.
- For a Google Workspace organisation, an **Internal** user-type client (project owned by the organisation) is exempt from verification **[V]** and may need admin approval. This is the best fit for HR teams on Workspace.

## 6. Alternatives

### 6.1 Each customer supplies their own OAuth client (BYO)
- **Pro:** no Google verification or CASA for us; data and consent stay entirely between the customer and Google; matches local-first; and avoids our client ID being a single point of failure or rate-limit.
- **Con:** the customer must create a Cloud project, enable the Gmail API, configure the consent screen, create a Desktop client, and paste the JSON into the app. That conflicts with the "nothing but onboarding" principle unless the wizard is excellent. Per-customer support burden, 5–10 minutes of setup for a technical admin, painful for a non-technical user.
- **Mitigation:** an in-app wizard with step-by-step screenshots, validation of the pasted client JSON, and a test connection. Offer an IT-admin-assisted package for Workspace customers.

### 6.2 Narrower scopes
Not possible for attachment download (section 3). `gmail.metadata` cannot read attachments, and is restricted anyway.

### 6.3 Server-less fallbacks, no restricted scope
1. **Manual attachment import (M2).** Always available, zero Google dependency.
2. **Watched folder (M6A) + user's own Gmail forwarding or automation.** For example, the user saves attachments into a folder by any means.
3. **User-owned Apps Script to Drive to Drive for desktop to watched folder [U].** A small script the *customer* installs in their own account saves matching attachments into a Drive folder; Google Drive for desktop syncs it to disk, and M6A picks it up. It uses Google's own tooling inside the user's account and needs no OAuth app from us. The script's author (the user) sees an authorization prompt only for their own script. This needs a feasibility spike (Apps Script quotas, Drive sync availability on Linux, where Drive for desktop is not offered) before relying on it.

### 6.4 Pre-verified intermediary providers (Nylas, Unipile, etc.)
Search results mention these as routes that avoid your own CASA. **Rejected:** they relay mailbox content through a third-party cloud, which contradicts the local-first rule, add recurring cost, and create a data-protection problem for HR data.

## 7. Decision matrix

| Option | Verification burden | Unattended reliability | Setup friction | Local-first | Cost |
|---|---|---|---|---|---|
| Our own verified client (public) | High (verification, maybe CASA) | Good once verified | Lowest (click "Connect Gmail") | Yes | Possible yearly assessment fee, effort |
| Our own client in Testing | None | **Poor (7-day tokens, test-user list)** | Low | Yes | Free | 
| BYO client, Workspace **Internal** | **None** | Good | Medium (wizard) | Yes | Free |
| BYO client, consumer, In production unverified | None | Probably good **[I]**, must test | Medium–high | Yes | Free |
| Manual import / watched folder | None | n/a (human or other tool) | Low | Yes | Free |

## 8. Recommendation, in order
1. **M6B build:** implement `gmail.readonly` with loopback + PKCE, token in the OS credential manager, and a **configurable OAuth client** (our dev client or a user-supplied client JSON). Designing for BYO from the start costs little and keeps both futures open.
2. **Dev/pilot:** our Cloud project, Testing mode, a short named test-user list. Document the 7-day re-auth.
3. **Early spike (M6B):** confirm refresh-token lifetime for an *In production, unverified, single-user* BYO project; this decides whether consumer-Gmail BYO is viable.
4. **Before first paid customers:** ask Google, via the verification process or the developer support channel, whether a local-only desktop app with no vendor server needs CASA. Get assessor quotes only if the answer is yes.
5. **Ship manual import and watched folders first (M2, M6A):** the product has value without Gmail.

## 9. M6B Gate Review (2026-11-29) — Ready for Owner Decision

### Current baseline
- **M6A tests verified passing:** 88 backend tests passed (1 skipped because Tesseract is installed), 17 frontend tests passed.
- **Offline fallbacks already live:** Manual file import (M2) and local watched folders (M6A) work 100% offline with zero Google dependency.
- **Egress guard already live:** `backend/app/core/network.py` (`check_egress`) already restricts Gmail outbound traffic exclusively to `accounts.google.com`, `oauth2.googleapis.com`, and `gmail.googleapis.com`, and blocks all traffic when **Offline mode** is ON.
- **Packages to add in M6B (all permissive):** `google-auth` (Apache-2.0), `google-auth-oauthlib` (Apache-2.0), `google-api-python-client` (Apache-2.0), and `keyring` (MIT). Exact versions and license metadata will be recorded in `docs/licenses.md` upon install.

### Decision options for M6B
1. **Option A (Recommended): Configurable BYO OAuth Client (`gmail.readonly` + Loopback PKCE + OS Keyring)**
   - Implement the full M6B Gmail connector using **`gmail.readonly`**, loopback redirect + PKCE, and OS credential manager (`keyring`), accepting a user-supplied Google Cloud Desktop OAuth client JSON at runtime (no secrets ever committed to Git).
   - **Why recommended:** Satisfies `GEMINI.md` (core required Gmail API import, inbound read-only, zero scraping), works immediately with zero Google verification for **Google Workspace Internal** deployments and dev/pilot test accounts, and requires **zero code changes** later when a commercial vendor-verified OAuth client is provisioned for public launch.
2. **Option B: Vendor-Verified Commercial OAuth Client Before M6B**
   - Hold M6B rollout until brand verification (domain + privacy policy), restricted-scope review (demo video + justification, several weeks), and Google's written ruling on whether CASA annual assessment applies to a local-only desktop app are completed.
3. **Option C: Manual / Watched-Folder Import Only (No Gmail API)**
   - Skip Gmail API entirely and rely on M2 + M6A. Avoids restricted scopes completely, but drops a core required feature in `GEMINI.md`.

### Open questions for owner sign-off
1. Confirm **Option A (BYO configurable OAuth client with `gmail.readonly`, loopback PKCE, and OS keyring)** to proceed with M6B implementation?
2. Which customers are you targeting first: **Google Workspace organisations** (Internal client — no verification, no 7-day token expiry) or **consumer Gmail** accounts?
3. When you prepare for public commercial launch (M9), do you plan to submit a vendor-owned verified OAuth client (providing domain, website, and privacy policy) once Google confirms CASA applicability?

## 10. Sources
- https://developers.google.com/workspace/gmail/api/auth/scopes
- https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification
- https://developers.google.com/terms/api-services-user-data-policy
- https://developers.google.com/identity/protocols/oauth2#expiration
- https://developers.google.com/identity/protocols/oauth2/native-app
- https://developers.google.com/workspace/gmail/api/reference/quota
- https://appdefensealliance.dev/casa (CASA overview; no price list on the page fetched)
- Third-party cost claims came from a web-search summary of vendor and blog pages (truto.one, unipile.com and similar). They are **unverified** and not relied on.
