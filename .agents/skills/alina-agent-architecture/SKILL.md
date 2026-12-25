---
name: alina-agent-architecture
description: Guide ALINA changes across memory, planning, orchestration budgets, tool execution contracts, and multi-provider cloud/local routing. Use when modifying ai_brain, agent_loop, cloud_brain, control/, or memory.
---

# ALINA Agent Architecture

- Preserve canonical contracts (`ActionResult` / `CommandOutcome`), shared root budgets (`call_context.orchestration_scope`), cancellation propagation, and `guard.call` authorization.
- Keep planning and execution separated; never let a retry/failover re-execute a completed side effect.
- Respect multi-provider defaults: `cloud_brain_enabled: false`, `cloud_zero_cost_only: true`, `cloud_background_allowed: false`, `cloud_allow_private_to_trial_providers: false`. Sensitive text/memories/tool results stay on local Ollama.
- Maintain compact tool-free prompts for pure chat/explanations (`_NO_TOOLS_SYSTEM_PROMPT`); never drop required schemas for operational requests.
