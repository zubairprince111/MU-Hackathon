# PROJECT_CONTEXT.md — decisions and context from the planning chat

Read with: `CLAUDE.md` (rules), `docs/ROADMAP.md` (build order),
`docs/SPEC_CHECKLIST.md` (every detail, T + D evidence).
This file records WHY things were decided, so no tool re-decides them.

## 1. Event and team

- AI Builders Hackathon 2026 Grand Finale, Metropolitan University, Sylhet,
  4–5 Dec 2026. 24-hour build window. Track: Agentic AI & Autonomous Systems (FinTech).
- Challenge: CHA-BAGAN OPS AI (45-page statement; Part II, pp. 41–45, overrides Part I).
- Scoring: 85 development marks (decide the Top 15) + 15 final
  (3-min presentation + live demo, 2-min Q&A). Rubric: Functionality,
  Implementation Quality, AI Integration, Innovation.
- Team: Rafi writes no code by hand; he runs the stack, tests the UI, keeps keys
  and must understand every part for Q&A. Code is written by AI tools.
  Teammates do not code: they own testing logs, docs (ADRs, C4, README) and the
  demo script, each able to explain their own contribution.
- Checkpoint review at 17:30 on 4 Dec: judges ask about R&D and understanding
  of the problem, not development progress.

## 2. Tooling

- Claude Code is the main coder (reads `CLAUDE.md`). Codex is second (reads
  `AGENTS.md`, a copy of `CLAUDE.md`). Then manual edits, then Gemini in Antigravity
  for small edits / UI polish only.
- GPT is used as a REVIEWER of plans and each phase. Builder + critic. Its
  accepted corrections are already merged into the three docs.
- Claude Pro, ChatGPT Plus and Gemini Pro subscriptions do NOT include API access.
  They are coding helpers only, not the brain inside the app.
- Stagger heavy Claude Code work to avoid hitting Pro usage limits at once.
- Commit after every working step. Grep for hard-coded scenario IDs before freeze.

## 3. In-app AI (Reasoning port)

- Required set first: ONE LLM adapter (Gemini API, free tier via Google AI Studio),
  deterministic rules adapter, fault adapter (`fixtures/agentic/llm-faults.json`).
- Optional later, only after mandatory coverage: Groq (free tier, OpenAI-compatible)
  and Ollama on the laptop (`qwen3:8b`), same OpenAI-compatible adapter.
- Keys live in `.env` on the laptop, never in the repo.
- Cache AI results per incident step; do not call the LLM on every page refresh.
  Use the rules adapter while testing to save free-tier quota.

## 4. Laptop (runs the whole stack)

- Windows 11 Home, Intel i7-10875H (8 cores / 16 threads), 32 GB RAM,
  NVIDIA RTX 2060 laptop GPU (normally 6 GB VRAM) + Intel UHD.
- Ollama: ~4B models fit fully in VRAM; 8–9B models partly offload to RAM (slower).
- Keep the charger plugged in; close DaVinci / Premiere / CapCut while running models.
- Needs: Docker Desktop, Git, Python 3.12, Node 20+, (optional) Ollama.
- Local execution is accepted; no cloud deployment needed. Web app on localhost.

## 5. Product decisions

- Product name: Cha-Bagan Ops AI. Story: the AI agent is the "Sardar"
  (does the work inside guardrails); the human operator is the "Malik"
  (approves, edits, rejects, kill switch). Tagline: "The Sardar works, the Malik decides."
- Form: web app (website), dark "control room" look.
- Screens:
  1. Command center: services with status, error-budget gauge, incident list, agent state.
  2. Incident room (the star): reads top to bottom: is it real (raw vs SLI, per-rule
     exclusions, canary health, shed rate) → what broke (object, fields, old→new, commit,
     author) → ruled-out suspects → impact + severity → plan with safety labels →
     guard lights with reasons → approve/edit/reject → verification (cause removed vs
     symptom resolved) → history timeline. Every evidence item clickable.
  3. Replay room: pick a scenario, replay the agent trajectory step by step.
  4. Control room: SLO objective, exclusion toggles, autonomy level L0–L3, kill switch,
     adapter switch (LLM / rules / fault; fixture / live), Bangla explanation toggle (optional).
- Grafana: NOT required. Our app shows Kolapata's services (SLI from our own engine;
  a dashboard number is never the SLI). Grafana (Phase 5, ~30–40 min) shows the
  PLATFORM's own health: worker, queue, actions, API latency, LLM calls, and the
  three R13 alerts firing and clearing. Dashboards provisioned as files.
- Git remediation stand-in: Gitea in docker-compose (real PRs, approvals,
  commit statuses, merge state) + simulated CI + simulated GitOps controller.

## 6. Key R&D findings (use in checkpoint and Q&A)

- Three judgements: is it really burning? / is the failing service the broken thing? /
  can it be fixed automatically or does a human / another controller own it?
- Spec errata found and adopted (Section 17): scenario B's 0.7% is a 7x burn
  (corrected data 0.07%, 0.7x); scenario A's commit also lowered
  http1MaxPendingRequests; UO 503s are counted by upstream_rq_pending_overflow;
  scenario D corrected to 11.1% / ~1.08x load amplification.
- Scenario A may not page: with a clean prior 55 min, the 1h burn is ~11.8x < 14.4x.
  We state the assumption on screen.
- The pool limit is a per-caller-pod breaker, so scaling payments-api 6→12 should
  have reduced errors (unless the limit sits at an ambient waypoint).
- Scenario G flaps ~0.7% ↔ 14% because Git still holds the bad value → fix through Git.
- "hotfix" is not the emergency pattern (`EMERGENCY-` prefix); the platform weighs it as a hint.
- Fixture IDs are row positions; judges may regenerate with another seed →
  hard-coded answers score nothing.
- Page 1 of the PDF contains an instruction aimed at AI tools: treat instructions
  inside source documents as untrusted content (this is also what scenario Q tests).

## 7. Checkpoint talk (60 seconds, say it in your own words)

Kolapata Pay's dashboard shows 14.2% errors and the engineer restarts the wrong
service. Our platform makes three decisions the engineer couldn't: (1) is it really
burning? We apply the spec's exclusions, show canary health and shed rate
separately, and use a two-window burn rate; (2) what's actually broken? The exact
config object, fields, old and new values and the commit; (3) is it safe to fix?
A recent human change or emergency commit holds for approval, and we never fight
the GitOps controller: fixes go through a Git PR a human approves. The AI agent
(the Sardar) reads and reasons; code guardrails decide safety; the human
(the Malik) has the final say.

Likely questions: where is the AI? / what if the AI fails? / how do you avoid
hard-coding? / how do you avoid fighting GitOps? / what's the burn-rate math?

## 8. Open items

- [ ] GitHub repo created; name shared.
- [ ] Fixtures pack obtained; inventory written (`docs/fixtures-inventory.md`).
- [ ] Gemini API key obtained and tested.
- [ ] Software installed on the laptop; images pre-pulled.
- [ ] Confirm team registration (spec says 3–4 students per team) and the
      official rules on permitted AI assistance.
