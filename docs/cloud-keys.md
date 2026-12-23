# Free cloud keys

VAVE's free cloud brain is a chain of free OpenAI-compatible tiers. Every provider
needs its own key, every provider keeps its own daily count, and a provider that is
spent, paused or broken hands the request to the next one. Only a fully empty chain
goes back to the local Ollama model.

Nothing here bills: every provider below has a free tier that does not require a card.
Free tiers are small and some use prompts to improve their models, so the cloud brain
is opt-in and the local model stays the default.

- Keys live in `config.local.json` under `cloud_api_keys`, one entry per provider.
  That file is git-ignored and never written into `config.json`.
- The cloud brain runs only when `cloud_brain_enabled` is on and a key is stored.
- Local caps per provider are in `assistant/cloud_brain.py` (`PRESETS`). A cap is
  there to keep a retry possible on the same day, not to mirror the provider exactly.
- A key the provider rejects (401/403) is remembered and skipped by the chain, so
  every turn does not pay for the same refusal. Saving a new key clears it.
- Counts reset at midnight on this computer's clock. Providers reset on their own
  schedule (often UTC), so a fresh local day can still meet a 429 on the first call.
  Cloud keys are included in the encrypted secrets backup
  (`docs/secrets-backup.md`); they are never in the bundle in plain form.

## Getting a key

**Start here:** Groq, then Google AI Studio, then Cerebras. Three keys give a working
chain in a few minutes, and the first two also read pictures for the screen-crop
feature. Every other provider is additive; the chain does not need them all.

The first run offers one optional key on the wizard's third step (with a **Test key** button); that step is skippable and changes nothing if you leave it alone. Everything below also works from **Settings → Connected Services**, where every provider has its own row.

Do these in any order, or press **Get key ↗** on a provider's row in Settings to open its page directly.

| Provider | Where | What to do |
| --- | --- | --- |
| **Z.AI** | <https://z.ai/manage-apikey/apikey-list> | Create an API key. Published `$0` models: `glm-4.7-flash` (200K ctx), `glm-4.5-flash` (128K ctx), `glm-4.6v-flash` (128K vision). Z.AI does not publish fixed RPM/TPM limits; VAVE keeps a conservative local guard of `zai_max_concurrency=1` to avoid `1302`/`1305` errors. |
| **Cloudflare Workers AI** | <https://dash.cloudflare.com/profile/api-tokens> | Create a Workers AI API token and copy your 32-char Account ID (`cloudflare_account_id`). Free tier: 10,000 Neurons/day resetting at `00:00 UTC`; VAVE defaults to a local 8,000 Neuron guard and only enables verified free-pool models. |
| **NVIDIA NIM** | <https://build.nvidia.com> | Sign in, open any model page, "Get API Key". Free prototyping tier (~40 RPM dynamic, no production use). **Privacy:** trial terms allow logging prompts to improve NVIDIA models, so VAVE blocks private/memory/screenshot data here by default (`cloud_allow_private_to_trial_providers: false`). |
| **Groq** | <https://console.groq.com/keys> | Sign in with Google or GitHub, "Create API Key", copy it once. Free tier: about 1,000 requests/day. |
| **Google AI Studio** | <https://aistudio.google.com/apikey> | Sign in with a Google account, "Create API key", pick or create a project, copy. Free tier limits are shown in AI Studio. |
| **Cerebras** | <https://cloud.cerebras.ai> | Sign up, open API Keys, create one. Free trial tier, very fast, small daily budget. |
| **Mistral** | <https://console.mistral.ai/api-keys> | Sign up, choose the free "Experiment" plan if asked, create an API key. |
| **GitHub Models** | <https://github.com/settings/tokens> | "Generate new token" → fine-grained → give it the account permission **Models: Read-only**. A classic token will not work. |
| **SambaNova** | <https://cloud.sambanova.ai/apis> | Sign up, open the API keys page, create one. Free developer tier with a daily allowance. |
| **NVIDIA NIM** | <https://build.nvidia.com> | Sign in, open any model page, "Get API Key". Free credits are attached to the account. |
| **OpenRouter** | <https://openrouter.ai/keys> | Sign up, create a key. Only the models marked `:free` cost nothing; the preset uses `openrouter/free`. |
| **Together AI** | <https://api.together.ai/settings/api-keys> | Sign up, create a key. Only model ids ending in `-Free` are free; the preset uses one of them. |
| **Hugging Face** | <https://huggingface.co/settings/tokens> | Create a token with the **Inference** permission (read is not enough for the router). |
| **Featherless** | <https://featherless.ai> | Existing paid plan or trial. Kept for installs that already had a Featherless key; skip it otherwise. |

Some providers ask for a phone number or a company name. If one refuses your account,
skip it: the chain does not need every provider, only more than one.

## Adding and testing keys in the app

Settings → **Free Cloud Brain** → **API keys**. Every provider has its own row.

1. Paste the key into that provider's field and press **Save** (or Enter). The key is
   written to `config.local.json`; it is not shown again, the field is cleared, and
   the row shows only its last four characters so you can tell keys apart. Pasting a
   key that another row already holds is refused before it is saved.
2. Press **Test** beside it. VAVE sends one real request to that provider only and
   prints the result in the row:
   - `OK in 1.2s - Groq answered: ready` means the key works.
   - `Groq rejected this key (401)` means the key is wrong, expired or from another
     account. Paste a fresh one.
   - `Groq returned 404 ...` means the model in the preset is not available to your
     account; the response text is shown so the reason is visible.
   - `Groq says the free limit is reached right now (429)` means the key is fine and
     the day's allowance is used up. Try again later or use another provider.
   - `Could not reach Groq: ...` is a network or proxy problem, not a key problem.
3. To change a key, paste the new one over the old and Save. To drop one, press
   **Remove** twice (the button becomes **Confirm** for six seconds). Removing the
   last key switches the cloud brain off.
4. **Vision** appears on the rows whose provider can read a picture (Groq, Google AI
   Studio, GitHub Models). It sends one real picture request and reports the answer,
   so the screen feature can be checked without a screen command.
5. **Test all** walks every saved key in order, one at a time, and finishes with
   `n of m connected`. Sequential on purpose: free tiers rate-limit bursts, so the
   checks are not fired in parallel. Only one check runs at a time; the buttons are
   inert while one is in flight.

Each row also carries its own state: today's count (`42/900 today`), `paused after a
429`, `daily cap spent`, or `rejected (401) - paste a fresh key`, plus when it was last
checked. That state survives a restart; the Test buttons only refresh it.

By default the card shows the providers that have a key plus the custom endpoint, with
**Show all 11** to expand it. A fresh install with no keys shows every row.

Test works whether or not the cloud brain switch is on, so keys can be checked before
anything is routed to them. A test is a real prompt: it costs one request at the
provider. It is deliberately not counted against the local daily budget, because a
check has to keep working on a day the budget has already stopped.

The provider dropdown above picks the **first** provider in the chain. The other keyed
providers are the standby order, shown on the "Automatic failover" line.

## Adding and testing keys from a terminal

Prefer the guided hidden-prompt setup (refuses credentials on CLI arguments):

```bash
python -m assistant.cloud_setup                      # configure Z.AI, Cloudflare, NVIDIA safely
python -m assistant.cloud_setup --only cloudflare    # one provider (token + 32-hex Account ID)
python -m assistant.cloud_setup --status             # readiness, tokens, Neurons, reset TZ
python -m assistant.cloud_setup --test               # minimal harmless connectivity check
python -m assistant.cloud_setup --discover-models    # read-only GET /models allowlist check
python -m assistant.cloud_setup --benchmark          # 7 synthetic non-side-effecting cases
```

Legacy single-provider CLI commands remain available:

```bash
python -m assistant.cloud_brain                       # provider table, chain, status
python -m assistant.cloud_brain --set-key groq        # hidden prompt for the key
python -m assistant.cloud_brain --set-key groq --verify
python -m assistant.cloud_brain --test groq           # one real request to Groq
python -m assistant.cloud_brain --test                # one real request through the chain
python -m assistant.cloud_brain --test-vision         # one real picture request
python -m assistant.cloud_brain --test-vision groq    # one provider's vision model
python -m assistant.cloud_brain --set-key groq --remove
```

`--set-key <provider> <key>` also accepts the key as a second argument, but a key on a
command line ends up in the shell's history, so the hidden prompt is the better habit.
`--test <provider>` checks exactly that provider and never falls back, so a green
result is about the key you asked about. `--test` with no provider tries the chain in
order and reports whichever provider answered.

Nothing needs restarting: settings are re-read on every call, so a key saved in one
window is usable in the next request.

## Check the whole picture

```bash
python -m assistant.cloud_brain     # what is keyed, in what order, how much is left
python main.py --doctor             # reports the cloud brain without spending a request
```

Each provider's usage and any 429 pause is in `data/cloud_usage.json`, reset by date.
`python main.py --doctor --repair` moves a corrupt copy aside if that file is damaged.

## When a key stops working

| What you see | What it means |
| --- | --- |
| `401` / `403` on Test | The key was revoked, expired, or belongs to a different project. Create a new one. |
| `404` on Test | Wrong model id for that account, or the endpoint changed. The provider's answer is printed. |
| `429` on Test or in the log | Free allowance reached. The key is fine; VAVE pauses that provider and uses the next. |
| Test OK, but replies come from the local model | Check that the switch is on and `cloud_brain_enabled` is true; `--doctor` says why the chain is empty. |
| A row says `rejected (401)` | The key was refused on a real request. That provider is skipped until you paste a new key; a successful Test clears the mark. |
| A provider is never used | It has no key, its key was rejected, its budget is spent, or it paused itself after a 429. |

## Zero-cost guard and privacy

- `cloud_zero_cost_only` (default `true`) restricts mixed free/paid providers (`zai`, `cloudflare`, `nvidia`, `openrouter`, `together`) to verified zero-cost model allowlists so newer paid iterations (such as `glm-5.3-flash`) are never called accidentally.
- Client-side guards cannot replace provider-side billing controls: keep accounts on free plans with no automatic paid overage / no card attached (or hard spend caps) to guarantee zero expenditure.
- `cloud_routing_mode`: `"auto"` (capability, context, privacy, budget, latency), `"manual"` (respects `cloud_provider` order), or `"local_only"` (keeps every turn on Ollama).
- `cloud_background_allowed` (default `false`) keeps unattended background jobs off cloud quotas; when enabled, `cloud_foreground_reserve_ratio` (default `0.25`) reserves headroom for interactive requests.
- `cloud_allow_private_to_trial_providers` (default `false`) blocks private text, memory context, and screenshots from reaching trial endpoints whose terms allow prompt logging for model improvement (`nvidia`).

A cloud prompt leaves this machine and reaches that provider's API. Anything private enough that you would not paste it into a website should stay on the local model (`cloud_routing_mode: "local_only"`, cloud switch off, or keys removed).
