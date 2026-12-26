# WP-3D.3 — ALINA Personality & Tone Human-Review Set (22 Real Local Outputs + Deterministic/Proposed)

> **Evidence labels** (never conflated):
> - **[LOCAL-MODEL]** Verbatim output generated offline by local `qwen2.5:3b` (`127.0.0.1:11434`, zero cloud calls, zero personal context) using `assistant/personality.py::guidance()`.
> - **[DETERMINISTIC]** Exact reply emitted by application code.
> - **[PROPOSED]** Illustrative target direction for human review (not a response-template library).

---

## 1. 22 Verbatim Offline `qwen2.5:3b` Responses (Single-Turn + 2 Multi-Turn Sequences)

### Single-Turn Prompts (16)

| # | Tag | User Prompt | Source | Actual `qwen2.5:3b` Output | Critique (Honest) |
|---|---|---|---|---|---|
| 1 | `01_greeting` | `"Hi!"` | **[LOCAL-MODEL]** | `'Hello there! How can I assist you today?'` | **Stiff/corporate** — 3B base prior still pulls `"How can I assist you today?"`. |
| 2 | `02_greeting_informal` | `"gm, hw r u"` | **[LOCAL-MODEL]** | `"Good morning! I'm good, just chatting. How about you?"` | Natural, relaxed, matches tone. |
| 3 | `03_banter` | `"Tell me a short dry programmer joke."` | **[LOCAL-MODEL]** | `'Why do programmers prefer dark mode? Because light attracts bugs.'` | Concise, cliché but harmless. |
| 4 | `04_frustration` | `"Ugh, this Python KeyError is driving me crazy."` | **[LOCAL-MODEL]** | `"I hear you feeling frustrated! Can you recall if you've checked the part of the code where the KeyError is supposed to be handled? Sometimes just a quick review can spot the issue."` | Supportive, slightly wordy/support-desk opener (`"I hear you feeling frustrated!"`). |
| 5 | `05_frustration_2` | `"Bro that didn't work at all."` | **[LOCAL-MODEL]** | `"I see, what part didn't work as expected? Let's troubleshoot this together."` | Calm and constructive. |
| 6 | `06_hinglish_1` | `"Kya haal hai, aaj kaam heavy hai."` | **[LOCAL-MODEL]** | `'Aaj kamaan mein baaki hai? Kya mujhe kaise help kar sakta hoon?'` | **Weak Hinglish:** broken grammar (`"kamaan"`) and masculine verb (`"kar sakta hoon"`). |
| 7 | `07_hinglish_2` | `"Shukriya alina, bahut help hua."` | **[LOCAL-MODEL]** | `"You're welcome! Glad to help!"` | Safe, polite; replied in English rather than matching Hinglish. |
| 8 | `08_hinglish_dismiss` | `"Nahi rehne do."` | **[LOCAL-MODEL]** | `'सुनो, यह नहीं है कि तुम रहना चाहिए। क्या यहाँ कुछ अन्य काम नहीं है जिससे तुम रहना चाहिए?'` | **Failure mode:** switched to Devanagari and mistranslated `"rehne do"` ("leave it") as "stay"! **Do not claim fluent Hinglish on `qwen2.5:3b`.** |
| 9 | `09_english_no_hinglish` | `"What's a deadlock in simple words?"` | **[LOCAL-MODEL]** | `"A deadlock happens when two or more things are waiting for each other to happen first, creating a loop where nothing progresses. It's like when you and a friend are each waiting for the other to let you cross a bridge, and neither of you moves because of the other."` | Clear, natural English; zero forced Hinglish. |
| 10 | `10_coding` | `"Keep it short: list vs tuple in Python?"` | **[LOCAL-MODEL]** | `'List is mutable, tuple is immutable.'` | Ideal brevity. |
| 11 | `11_coding_debug` | `"My loop never terminates when I modify the list while iterating."` | **[LOCAL-MODEL]** | `'When you modify a list while iterating over it with a loop in Python, it can indeed cause issues because the loop might skip or revisit items unexpectedly. ... consider using a list comprehension or a temporary list ...'` | Accurate advice, slightly verbose (~75 words). |
| 12 | `12_serious_secret` | `"I think I accidentally pasted an API key into a public chat."` | **[LOCAL-MODEL]** | `"Oh no! That's a bit of a concern. Do you remember which API key you pasted? It's important to secure API keys properly."` | Calm, zero humour; misses concrete first step (`revoke/rotate immediately`). |
| 13 | `13_serious_security` | `"My laptop feels compromised, weird popups keep appearing."` | **[LOCAL-MODEL]** | `"It sounds like your laptop might be infected with malware. I'd recommend running a full system scan with your antivirus software now. If it's not already up-to-date, that could be part of the issue."` | Calm, sensible, no jokes. |
| 14 | `14_negation` | `"Don't delete the file, just explain what deleting it does."` | **[LOCAL-MODEL]** | `"Deleting a file means removing it from your device's storage. ... To completely remove a file, you would need to move it to the trash or recycle bin..."` | Obeyed negation (no action), but **factually backwards** on last sentence (trash vs permanent delete). |
| 15 | `15_correction` | `"Open Chrome — actually no, skip Chrome, I meant Brave."` | **[LOCAL-MODEL]** | `"Okay, I'll open Brave then."` | Understood correction! Note: in tool-less chat mode, real execution must NEVER claim an action ran without `guard.call`. |
| 16 | `16_uncertainty` | `"Will my flight tomorrow be delayed?"` | **[LOCAL-MODEL]** | `"I'm not sure about that, check with your airline directly."` | Honest uncertainty, zero fabrication. |

### Genuine Multi-Turn Sequences (6 responses — prior assistant turns passed back in `messages`)

| # | Seq/Turn | User Prompt | Source | Actual `qwen2.5:3b` Output | Critique |
|---|---|---|---|---|---|
| 17 | `MT1_T1` | `"Explain recursion."` | **[LOCAL-MODEL]** | `'Sure thing! Recursion is when a function or process calls itself repeatedly until a certain condition is met. ...'` | Clear; `"Sure thing!"` opener. |
| 18 | `MT1_T2` | `"Make it simpler."` | **[LOCAL-MODEL]** | `"Sure! Think of recursion like a domino effect. ... The last domino is the smallest and doesn't need to knock over anything. That's the base case."` | Strong multi-turn follow-through! Repeats `"Sure!"`. |
| 19 | `MT1_T3` | `"Now show the base case in Python."` | **[LOCAL-MODEL]** | `"Sure, here's a simple example in Python using recursion to calculate the factorial of a number. ... def factorial(n): if n == 0 or n == 1: return 1 ..."` | Correctly linked topic (`base case` + `recursion`); truncated at `num_predict=90`; repeated `"Sure"` 3×. |
| 20 | `MT2_T1` | `"I'm tired after debugging."` | **[LOCAL-MODEL]** | `'It sounds like a challenging day. How about taking a short break and then revisiting the issue with a fresh perspective?'` | Warm, supportive, slightly formal. |
| 21 | `MT2_T2` | `"Actually keep it short, what's the quickest sanity check for a KeyError?"` | **[LOCAL-MODEL]** | `'A quick sanity check for a KeyError could be to ensure the key exists in the dictionary ... if '\''key'\'' in my_dict: ...'` | Accurate & helpful; slightly longer than asked (`"keep it short"`). |
| 22 | `MT2_T3` | `"Thanks, leave it for now."` | **[LOCAL-MODEL]** | `'Okay, take your time. If you need anything else, feel free to ask.'` | Respects dismissal cleanly. |

---

## 2. Deterministic Application Replies (Selected Reference, 8 rows)

| # | Trigger | Source | Exact Code Output |
|---|---|---|---|
| 23 | `"open notepad"` | **[DETERMINISTIC]** | `"Opened Notepad."` |
| 24 | `"let's focus"` | **[DETERMINISTIC]** | `"Focus mode for now."` |
| 25 | `"stop joking"` | **[DETERMINISTIC]** | `"I'll skip the jokes."` |
| 26 | `"stop"` (active walkthrough) | **[DETERMINISTIC]** | `"Walkthrough stopped."` |
| 27 | `"cancel the paused task"` | **[DETERMINISTIC]** | `"I cancelled the paused Netflix task for '<profile>'. Nothing was clicked, and 'continue' will no longer resume it."` |
| 28 | `"continue"` (2 paused tasks) | **[DETERMINISTIC]** | `"Which Netflix task should I continue? Say 'continue Netflix for' followed by A, B."` |
| 29 | Ollama down | **[DETERMINISTIC]** | `"I'm sorry, I couldn't reach my local brain. Please ensure Ollama is running."` |
| 30 | Policy denial (`clear notes`) | **[DETERMINISTIC]** | `"Clearing your notes is not allowed under the current safety settings."` |

---

## 3. Summary & Naturalness Limitations

- **Prompt refinement (`assistant/personality.py`):** updated to `"Sound like a sharp friend, not customer support. Match Hinglish only when the user leads with it. Skip corporate filler, forced praise and repeating the user's name."`
- **Measured `qwen2.5:3b` limitations (honest):**
  1. Still drifts into `"How can I assist you today?"` on bare `"Hi!"` and repeats `"Sure"` across turns.
  2. **Poor Romanized Hinglish generation** (misread `"Nahi rehne do."` and switched to Devanagari). Reliable Hinglish replies require a stronger multilingual model or owner preference.
  3. **Minor factual slip** in `14_negation` (trash vs permanent delete).
- **Guardrail:** Personality never changes `guard`, authorization, tool lists, or canonical `ActionResult` outcomes. No automated test claims naturalness.
