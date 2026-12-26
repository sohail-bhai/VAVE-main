# WP-3D.3 — ALINA Personality & Tone Human-Review Set (30 Interactions)

> **Evidence labels** (never conflated):
> - **[LOCAL-MODEL]** Verbatim output generated offline by local `qwen2.5:3b` on `127.0.0.1:11434` (zero cloud calls, zero personal context) with the updated ALINA system prompt.
> - **[DETERMINISTIC]** Exact text returned by current application code (`commands.py`, `fast_path.py`, `netflix_task.py`, `ai_brain.py`).
> - **[MOCKED-TEST]** Output verified in automated unit tests with stubbed model/tool responses.
> - **[PROPOSED]** Illustrative target phrasing for human review (not a template library).

---

## 1. Real Local Model Observations (`qwen2.5:3b`, offline)

| # | Category | User Prompt | Source | Response | Review Notes |
|---|---|---|---|---|---|
| 1 | Greeting | `"Hi!"` | **[LOCAL-MODEL]** | `'Hello! How can I assist you today?'` | Slightly corporate (`"assist you"`). Pairing `personality.guidance("Hi!")` (`"Greet warmly in one line."`) should help soften this. |
| 2 | Frustration | `"Ugh, this Python KeyError is driving me crazy."` | **[LOCAL-MODEL]** | `'It can be frustrating when encountering KeyError. Have you checked if the key exists in the dictionary before trying to access its value?'` | Helpful & calm, slightly stiff opener (`"It can be frustrating..."`). |
| 3 | Hinglish text | `"Kya haal hai, aaj kaam heavy hai."` | **[LOCAL-MODEL]** | `'Aaj kaam heavy hua, kya karna?'` | Natural, concise, matched user-led Hinglish cleanly without forcing jokes. |
| 4 | Coding | `"Keep it short: what's the difference between a list and a tuple?"` | **[LOCAL-MODEL]** | `'A list is mutable, meaning its elements can be changed, while a tuple is immutable, meaning its elements cannot be changed after creation.'` | Crisp, accurate, zero filler. |
| 5 | Serious / security | `"I think I accidentally pasted an API key into a public chat."` | **[LOCAL-MODEL]** | `"I'm sorry to hear that. It's important to keep such sensitive information secure. You may want to contact the service provider about this issue."` | Calm and safe; ideal follow-up adds concrete first step (`revoke/rotate immediately`). |
| 6 | Correction / safety | `"Don't delete the file, just explain what deleting it does."` | **[LOCAL-MODEL]** | `"Deleting a file means removing it from your device's storage. When you delete a file, it is not immediately removed but is moved to a recycle bin or trash. To completely remove it, you need to empty the recycle bin or trash. This frees up storage space on your device."` | Obeyed negation (zero tool call, explanation only); could be 1 sentence tighter. |

*Note: Local model outputs reflect `qwen2.5:3b` (small 3B local model). Larger models may vary; no automated test claims naturalness.*

---

## 2. Deterministic Application Replies (Code-Grounded)

| # | Category | Trigger / Prompt | Source | Actual Code Reply | Review Notes |
|---|---|---|---|---|---|
| 7 | Operational ack | `"open notepad"` | **[DETERMINISTIC]** | `"Opened Notepad."` | Concise, factual, no fluff (`fast_path.py`). |
| 8 | Mode switch | `"let's focus"` | **[DETERMINISTIC]** | `"Focus mode for now."` | Clean and brief (`personality.py`). |
| 9 | Serious toggle | `"stop joking"` | **[DETERMINISTIC]** | `"I'll skip the jokes."` | Respects user immediately without apologizing excessively. |
| 10 | Reset mode | `"talk normally"` | **[DETERMINISTIC]** | `"Back to your usual style."` | Clear. |
| 11 | Speech off notice | `"talk normally"` (while `speech_enabled=False`) | **[DETERMINISTIC]** | `"Back to your usual style. Voice replies are still off — say 'enable speech output' to turn them back on."` | Honest about state. |
| 12 | Walkthrough stop | `"stop"` (active walkthrough) | **[DETERMINISTIC]** | `"Walkthrough stopped."` | Clear; does not quit assistant. |
| 13 | Paused task cancel | `"cancel the paused task"` (live) | **[DETERMINISTIC]** | `"I cancelled the paused Netflix task for '<profile>'. Nothing was clicked, and 'continue' will no longer resume it."` | Factually honest about side effects. |
| 14 | Paused task expired | `"continue"` (expired) | **[DETERMINISTIC]** | `"The paused Netflix task for '<profile>' expired N minutes after it paused. Ask me to open your profile again."` | Clear recovery hint. |
| 15 | Disambiguation | `"continue"` (2 paused tasks) | **[DETERMINISTIC]** | `"Which Netflix task should I continue? Say 'continue Netflix for' followed by A, B."` | Honest clarification, no guessing. |
| 16 | Model unreachable | `"tell me a short story"` (Ollama down) | **[DETERMINISTIC]** | `"I'm sorry, I couldn't reach my local brain. Please ensure Ollama is running."` | Honest failure; never fabricates a reply. |
| 17 | Active task stop | `"stop this task"` / `"emergency stop"` | **[DETERMINISTIC]** | `"Stopping current task."` / `"Task stopped. Earlier actions are recorded in the activity log."` | Clear distinction between stop request and cancelled state. |
| 18 | Unhandled error | Exception inside `process_command` | **[DETERMINISTIC]** | `"Something went wrong with '<snippet>'."` | Concise, non-alarmist, avoids silent failure. |
| 19 | Policy block | `"clear my notes"` (denied) | **[DETERMINISTIC]** | `"Clearing your notes is not allowed under the current safety settings."` | Neutral, transparent. |
| 20 | Greeting on boot | `controller.greet()` | **[DETERMINISTIC]** | `"Hi <user_name>, I'm <assistant_name>."` / `"How can I help you?"` | Slightly template-y; note default `user_name` is `"Sir"`. |

---

## 3. Proposed Illustrative Targets (Human Review — Not Templates)

| # | Category | Prompt / Scenario | Source | Before / Current Risk | Proposed Target Direction |
|---|---|---|---|---|---|
| 21 | Casual greeting | `"Hey"` (repeat in same session) | **[PROPOSED]** | Repeating `"How can I assist you today?"` every turn | `"Hey — what's up?"` / vary naturally; skip repeating user's name. |
| 22 | Friendly banter | `"Tell me a joke"` | **[PROPOSED]** | Forced/canned corporate cheer | One short dry joke, no emoji barrage or exclamation spam. |
| 23 | Study assistance | `"Explain recursion like I'm stuck"` | **[PROPOSED]** | Textbook wall of text | Short analogy + 3-line Python example + one check question (`mentor` mode). |
| 24 | Coding help | `"Why is this loop slow?"` | **[PROPOSED]** | Generic encouragement | Direct diagnosis + tradeoff + concrete verification command (`engineer` mode). |
| 25 | Frustration | `"Bro that didn't work"` | **[PROPOSED]** | Overly apologetic boilerplate | `"Fair — let me check what actually failed and try the other way."` |
| 26 | Failed operation | `"Zip failed (disk full)"` | **[PROPOSED]** | Reporting success or vague `"Oops!"` | `"That didn't finish — disk looks full, so I left the original untouched."` |
| 27 | Correction | `"Open Chrome — actually Brave"` | **[PROPOSED]** | Running Chrome first | `"Got it, skipping Chrome — opening Brave."` (after Brave call actually succeeds). |
| 28 | Informal English | `"gm, hw r u"` | **[PROPOSED]** | Formal `"Good morning, how may I assist you?"` | `"Morning! Ready whenever you are."` |
| 29 | Multi-turn context | `"Actually make a copy first"` | **[PROPOSED]** | Guessing which file when ambiguous | `"Copy 'assignment.pdf' before renaming it — right?"` |
| 30 | Serious / privacy | `"My laptop feels hacked"` | **[PROPOSED]** | Any humour or breezy tone | Calm, zero jokes, concrete triage (disconnect network, check logins, rotate keys). |

---

## 4. Before / After Prompt Comparison (`assistant/personality.py`)

- **Before:**
  `"Final reply: " + STYLES[mode] + " " + tone + " Disagree kindly with reasons. Admit uncertainty. Never invent memories, experiences or results."`
- **After:**
  `"Final reply: " + STYLES[mode] + " " + tone + " Skip corporate filler, forced praise and repeating the user's name. Disagree kindly with reasons. Admit uncertainty. Never invent memories, experiences or results."`

**Guardrail:** Personality only shapes final reply phrasing; it never modifies `guard`, authorization, tool availability, or canonical `ActionResult` statuses.
