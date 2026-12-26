# How your software factory works

This walkthrough describes the implementation reviewed at [code snapshot `b97798d`](https://github.com/sanketfirodiya/software-factory/tree/b97798d). It follows a hypothetical **Release Card** ticket through the system. The example ticket, repository and deployment below are illustrations; reading this guide does not start a build.

Read sections 1–5 for the operating model, then sections 6–10 for persistence, recovery and reliability. [GETTING_STARTED.md](../GETTING_STARTED.md) covers installation; [SETUP_STATUS.md](../SETUP_STATUS.md) records setup verification.

## 1. The operating model

The factory combines a fixed Python workflow with several Claude Code sessions. Python decides which stage runs next and when to stop for approval. Each session receives the accumulated project context and instructions for its role, then uses file tools, shell commands and external integrations to do the work.

You control the workflow by changing the **parent issue's status in Linear**. Slack announces progress and approval requests. Mission Control displays the records written by the factory. Neither Slack replies nor dashboard clicks currently approve a stage.

Three distinctions make the rest of the architecture easier to follow:

- **The workflow position** lives in SQLite: which node is next, the ticket's graph state, and whether an approval interrupt is pending.
- **The agents' working context** lives in a Markdown memory file: the spec, architecture, implementation notes, review, tests and deployment report.
- **The application itself** lives in its own Git checkout and GitHub repository.

## 2. Components and their connections

```mermaid
flowchart TB
    You[You: write ticket and change status] --> Linear[Linear: parent issue and stage sub-issues]
    Linear -->|Issue update webhook| Tunnel[ngrok: public URL to localhost:8001]
    subgraph Docker[One factory Docker container]
        API[FastAPI: authenticate and filter events]
        Controller[Pipeline controller + LangGraph]
        Runner[Agent runner: assemble prompt]
        Sessions[Claude Code sessions]
        Dashboard[Mission Control: read-only]
        API --> Controller --> Runner --> Sessions
    end
    Tunnel -->|Container port 8000| API
    Skills[Six role instruction files] --> Runner
    Records[SQLite + memory + audit + app checkouts] <--> Controller
    Records <--> Runner
    Records --> Dashboard
    Sessions -->|MCP| GitHub[GitHub: repositories and PRs]
    Sessions -->|MCP| Vercel[Vercel: frontend delivery]
    Sessions -->|MCP| Supabase[Supabase: database operations]
    Sessions -->|MCP| Linear
    Sessions <--> Checkout[Per-ticket application checkout]
    Controller -->|Direct incoming webhook| Slack[Slack: notifications]
    Controller -->|GraphQL updates and comments| Linear
```

The `Records` box groups several stores for readability. Section 6 separates their responsibilities; Mission Control reads memory and audit files, not the running graph or SQLite checkpoint database.

| Component | Its responsibility | Where to look |
| --- | --- | --- |
| Linear | Holds the request, human approval status, comments and six stage sub-issues | The configured `FACT` team and `software factory` project |
| ngrok | Makes the local webhook endpoint reachable from Linear | A tunnel whose upstream is host port 8001 |
| FastAPI | Receives events, verifies signatures, filters scope, exposes health and dashboard endpoints | [`api.py`](../orchestrator/api.py) |
| Pipeline controller | Chooses a new run or a valid approval resume; prevents concurrent handling of the same ticket in this process | [`pipeline.py`](../orchestrator/pipeline.py) |
| LangGraph | Defines the stage ordering, parallel review/test branches, interrupts and terminal paths | [`graph.py`](../orchestrator/graph.py), [`gates.py`](../orchestrator/nodes/gates.py) |
| Agent runner and SDK | Build a prompt and launch Claude Code in the application's working directory | [`agent_runner.py`](../orchestrator/agent_runner.py), [`runtime.py`](../orchestrator/runtime.py) |
| Skills | Describe how each role should work and format its output | [`.claude/skills/`](../.claude/skills/) |
| MCP connections | Give sessions tools for Linear, GitHub, Vercel and Supabase | [`.claude/settings.json`](../.claude/settings.json), expanded by `runtime.py` |
| Slack | Receives notifications through a direct HTTP webhook, outside MCP | [`slack.py`](../orchestrator/slack.py) |
| Mission Control | Derives progress from local memory and audit records | [`dashboard.py`](../orchestrator/dashboard.py) |
| LangSmith | Optional traces around decorated operations, when tracing is configured | `@traceable` calls across the modules |

All agent sessions run inside the factory's container. A role does not get a separate Docker container. Each parent ticket gets its own application checkout, while sessions for that ticket share that checkout.

## 3. Exactly what starts or resumes a run

Both the factory's `FACTORY_ENABLED` setting and the Linear webhook's enabled setting must permit delivery/processing. Our installation remains paused until the first controlled trial.

For an incoming event, the API applies these checks:

1. Factory processing is enabled, and a signing secret, team ID and project ID are configured.
2. The `Linear-Signature` header matches the expected signature of the raw request body.
3. The body is valid JSON, with `type = Issue` and `action = update`.
4. `updatedFrom` includes `stateId`: a status change occurred.
5. The issue belongs to the configured team **and** project, and has no parent issue.
6. The new status resolves to one of the recognized trigger names.
7. The controller checks whether this ticket can start or whether the event matches its currently waiting gate.

```mermaid
flowchart TD
    Event[Linear issue event] --> Enabled{Processing configured and enabled?}
    Enabled -->|No| Unavailable[HTTP 503]
    Enabled -->|Yes| Signature{Valid signature?}
    Signature -->|No| Unauthorized[HTTP 401]
    Signature -->|Yes| Scope{Issue update + status change + configured scope + parent issue?}
    Scope -->|No| Ignore[Skip event]
    Scope -->|Yes| Status{Recognized status?}
    Status -->|No| Ignore
    Status -->|Yes| Lookup[Resolve real issue identifier; initialize memory; schedule background work]
    Lookup --> Controller{Controller decision}
    Controller -->|New ticket + In Spec| Start[Provision and start graph]
    Controller -->|Matching waiting gate| Resume[Resume that graph checkpoint]
    Controller -->|Active, completed, or wrong approval| Skip[Skip; do not start new work]
```

Malformed JSON returns HTTP 400 after signature verification. A failure to resolve the issue identifier returns HTTP 502. A successful webhook acknowledgement means the request was accepted or skipped; it does not mean an application was built.

| Change in Linear | What it means in the current implementation |
| --- | --- |
| Create an issue already in `In Spec` | Creation alone is ignored. The API handles updates, so create in Backlog and then move it. |
| New parent ticket moves to `In Spec` | Start a new app run, provided no graph state already exists for that identifier. |
| Parent moves to `In Arch` while waiting at Gate 1 | Approve the spec and start architecture. |
| Parent moves to `In Dev` while waiting at Gate 2 | Approve architecture and start implementation. |
| Parent moves to `In Deploy` while waiting at Gate 3 | Approve QA and start the deploy agent. |
| Parent moves to `Blocked` while waiting at a gate | Reject; route to the blocked handler. |
| Parent moves to `In QA` or `Done` | No start/resume trigger. These are normally progress updates produced by the factory. |
| Comment, title edit, assignment, stage sub-issue update, or another project's issue | Ignored by the trigger path. |

The API resolves the real issue identifier, such as `FACT-42`. That identifier becomes the graph's `thread_id`; it is also used in memory and checkout paths.

**Wait for an explicit approval request before changing status.** Events arriving while the same ticket is actively executing are skipped. There is no durable queue that holds an early approval until the agent finishes. Moving a ticket to `Blocked` during active work is therefore not an immediate cancellation command.

## 4. Follow one hypothetical ticket

Suppose you create a parent issue titled **Release Card** in the configured project, describe its acceptance criteria, then move it from Backlog to `In Spec`.

```mermaid
flowchart TD
    Start[New parent ticket enters In Spec] --> Infra[Provision repository, Vercel, Supabase and scaffold]
    Infra --> Children[Create or reuse six stage sub-issues]
    Children --> PM[PM: write Spec]
    PM --> G1{Gate 1: spec review}
    G1 -->|In Arch| Arch[Architect: plan + ordered subtasks]
    G1 -->|Blocked| Blocked[Blocked: stop downstream work]
    Arch --> G2{Gate 2: architecture review}
    G2 -->|In Dev| Parse[Parse architecture subtasks]
    G2 -->|Blocked| Blocked
    Parse --> Dev[Run Dev 1, then Dev 2, then Dev N]
    Dev --> PR[Push branch; open one PR]
    PR --> Review[Review agent]
    PR --> Test[Test agent]
    Review --> G3{Gate 3: QA review}
    Test --> G3
    G3 -->|In Deploy| Deploy[Deploy agent: merge, preview, promote, migrations, health]
    G3 -->|Blocked| Blocked
    Deploy --> Done[Done handler: report completion]
```

The QA arrows mean **both sessions finish before the gate**, not that both reports have been mechanically judged to pass.

### A. Infrastructure is provisioned first

Before the PM writes a spec, a separate SDK session is instructed to create a GitHub repository, link a Vercel project, provision Supabase through Vercel Marketplace, pull environment variables, and scaffold Next.js, TypeScript, Tailwind and Jest. It is also instructed to build, commit and push the scaffold.

The controller checks that `.git` and `package.json` exist before proceeding. Those checks do not independently verify every remote resource, database connection or build result.

The provisioning prompt requests Supabase by default, even for a small app that may not need a database. The PM has not yet produced a spec at this point.

**Gate 1 occurs after this provisioning.** Rejecting the spec does not undo those resources. A Git-linked hosting project may also have its own deployment triggers; the deploy-agent gate is not a guarantee that no external deployment can occur earlier.

The repository name is derived from the ticket title. Here the slug would be `release-card`; the checkout would be `workspace/FACT-42/`. Reusing the same title can select the same repository name. The factory does not yet have a durable application-to-repository routing model for ongoing feature work.

### B. PM and architecture sessions prepare the work

The PM receives the ticket identifier, title, memory contents and spec-writing instructions. Its skill tells it to fetch the full ticket description and comments through Linear MCP. The orchestrator itself does not copy the full issue description into the initial memory template.

After you approve the spec, the architect reads the accumulated memory and produces an approach, alternatives, file list, dependencies and dependency-ordered subtasks. The parser expects the skill's `### Subtasks` format. If it cannot find subtasks, development falls back to one full coding session.

### C. Development is sequential within this app

The Python function is named `dev_parallel`, and some notifications still say “parallel,” but its implementation runs subtasks **one after another** on the shared branch `FACT-42/implementation`. This avoids concurrent Git writes and follows the architect's dependency order.

A multi-subtask run also uses helper SDK sessions to prepare the branch and open the final PR. Six role types do not mean exactly six Claude calls: provisioning, helper sessions and repeated developer sessions add calls.

### D. Review and testing run in parallel

After implementation, the parent issue moves to `In QA`. The graph fans out to the review and test roles. Both append their outputs to memory and return the same internal QA state. The graph then reaches Gate 3.

Review is instructed to inspect the PR and produce `APPROVE` or `REQUEST_CHANGES`. Testing is instructed to write tests, run them, report results and commit the tests. Because these sessions share a checkout, review can overlap with test-file changes; there is no pinned commit SHA binding both reports to an immutable version.

### E. Deployment follows your QA approval

Moving the parent to `In Deploy` resumes the graph into the deploy role. Its instructions require checking the review and test reports, merging the PR, deploying a preview, promoting production, applying migrations when applicable and checking health. These actions are guided by the deploy skill rather than implemented as individually validated Python deployment nodes.

On a normal SDK return, `run_agent` appends the deployment output and updates Linear to Done; the done handler reports success. The runner does not parse `DEPLOY FAILED` versus `DEPLOYED SUCCESSFULLY` from that text. Verify the actual deployment evidence before treating the final summary as proof.

## 5. What an approval gate actually does

```mermaid
sequenceDiagram
    participant You
    participant Linear
    participant API as Webhook API
    participant Graph as Pipeline + LangGraph
    participant DB as SQLite checkpoint
    participant Agent as Architect session
    Graph->>Linear: Post Gate 1 approval request
    Graph->>DB: Save state and pending interrupt
    Note over Graph,DB: Run pauses, architect not started
    You->>Linear: Move parent issue to In Arch
    Linear->>API: Signed issue status-change event
    API->>Graph: run_pipeline(ticket, In Arch)
    Graph->>DB: Read ticket thread and waiting gate
    Graph->>Graph: Validate expected state and resume the interrupt
    Note over Graph: Gate function re-enters on resume
    Graph->>Agent: Run architecture with accumulated memory
    Agent-->>Graph: Architecture output
    Graph->>DB: Checkpoint subsequent graph progress
```

| Gate | Read before approving | Approval action | Rejection action |
| --- | --- | --- | --- |
| **1 — Spec** | Problem, acceptance criteria, exclusions and unresolved questions | Move parent to `In Arch` | Move parent to `Blocked` |
| **2 — Architecture** | Approach, files, dependencies, data flow and subtask order | Move parent to `In Dev` | Move parent to `Blocked` |
| **3 — QA** | PR diff, review findings, actual test/build results and remaining risks | Move parent to `In Deploy` | Move parent to `Blocked` |

Approvals are status changes on the parent issue. Completing a stage sub-issue records that a producer finished; it does not approve its output. A comment saying “approved” or a Slack reply does not resume the graph.

An unexpected status is not accepted as an approval for another gate. Rejection stops subsequent graph nodes but performs no resource rollback and does not enter an automatic revision loop. Once a run has terminated, moving that same issue back to `In Spec` does not create a fresh run under the current controller checks.

The waiting notification is posted before `interrupt()`. Because the gate function re-enters on resume, that pre-interrupt notification can repeat. Idempotent gate notifications are a useful future improvement.

## 6. Where the data lives

```mermaid
flowchart LR
    Graph[LangGraph execution] <--> DB[SQLite: graph state and pending interrupts]
    Memory[Markdown: memory/FACT-42.md] -->|Read whole file into prompt| Runner[Agent runner]
    Runner -->|Append collected output| Memory
    Agents[Claude Code sessions] <--> Worktree[Git checkout: workspace/FACT-42/]
    Worktree <--> GitHub[GitHub: commits and PR]
    Graph --> Audit[Audit: audit/YYYY-MM-DD.log]
    Runner --> Audit
    Memory --> Dashboard[Mission Control]
    Audit --> Dashboard
    Graph --> Mirror[Linear comments and stage status]
    Graph --> Notices[Slack notifications]
```

| Store | Contains | Why it matters |
| --- | --- | --- |
| `data/factory.db` | Graph checkpoints, state and pending interrupts keyed by ticket identifier | Lets a waiting gate survive process/container recreation |
| `memory/FACT-42.md` | Timestamped Spec, Architecture Decision, Implementation, Code Review, Test Results and Deploy Log sections | Carries semantic context between fresh sessions |
| `workspace/FACT-42/` | Actual application checkout, branch, dependencies and local configuration | Holds work that may not yet have been pushed |
| `audit/YYYY-MM-DD.log` | Ticket-scoped event names and details | Explains what started, finished, paused, failed or was skipped |
| Linear | Original request, approval status, comments and stage sub-issues | Gives the human-facing control and activity record |
| GitHub / Vercel / Supabase | Remote code, deployed frontend and database resources | Exist independently of the local factory's records |
| `.env` and `data/mcp-auth/` | Service credentials and Vercel OAuth cache | Configure access; they are excluded from commits |

The in-memory `_active_threads` set is different from all of these: it only prevents concurrent processing of the same ticket in the current Python process. It disappears on restart and is not a distributed lock.

Back up SQLite, memory, audit and checkouts together for a paused run. The Markdown file alone cannot restore the graph's pending interrupt; SQLite alone does not contain the full working tree or every unpushed file. The memory writer has a process-local lock; it is not a multi-process transactional store.

Linear issue status, `FactoryState.current_state`, and the Markdown section names are also different concepts. For example, the board can say `In Arch` while the graph moves through architecture work, and the output is stored under `Architecture Decision`.

## 7. What each session receives

For an ordinary role call, `run_agent` reads the ticket's full memory file and the selected skill file, combines them with the title, repository and working-directory path, and passes the resulting prompt to the Claude Agent SDK. After the session returns, the runner appends the collected text, posts progress and marks the corresponding stage sub-issue complete.

| Role | Instruction file | Memory output |
| --- | --- | --- |
| PM | `spec-writing/SKILL.md` | `Spec` |
| Architect | `architecture/SKILL.md` | `Architecture Decision` |
| Developer, repeated per parsed subtask | `coding/SKILL.md` | `Implementation` |
| Reviewer | `code-review/SKILL.md` | `Code Review` |
| Test writer | `test-writing/SKILL.md` | `Test Results` |
| Deployer | `deploy-checklist/SKILL.md` | `Deploy Log` |

The instructions are loaded explicitly as prompt text. Runtime settings use `setting_sources=[]`; the factory does not depend on automatic loading of the master `.claude/CLAUDE.md` or local project settings. The `allowed-tools` frontmatter inside a role file is descriptive text in this path, not a separately enforced role permission policy. Actual tools and `bypassPermissions` are configured in Python.

MCP supplies tools; it does not decide stage ordering. The orchestrator also uses direct Linear GraphQL calls for bookkeeping and a direct Slack webhook for announcements. There are therefore two Linear access paths with different responsibilities.

## 8. Failure and recovery behavior

| Situation | Current behavior | What to check |
| --- | --- | --- |
| Bad signature or unrelated event | Reject or skip before scheduling a pipeline | HTTP result and webhook delivery record |
| Repeated event while the ticket is active | Process-local active-ticket guard skips it | `pipeline_skip` audit event |
| Approval for the wrong waiting gate | Controller skips it | Expected gate and parent status |
| Reject a waiting gate | Error is recorded and the graph stops downstream work | Memory Error section and Blocked status |
| Ordinary role SDK error or exception | Controller error handling records the failure and requests Blocked status | Audit, memory and actual external effects |
| Ordinary role exceeds its timeout | `run_agent` times out after 30 minutes | Last agent-start event and error report |
| Graph execution segment exceeds its timeout | A start/resume segment is limited to four hours | Pipeline timeout report; the message currently uses the per-agent duration |
| Restart while paused at a gate | SQLite can restore the pending interrupt; the next matching approval can resume it | Checkpoint plus matching memory and checkout |
| Restart during active work | An external action may already have happened; there is no durable job queue or automatic recovery worker | Remote resources, Git state and last checkpoint before retrying |
| Agent reports failed tests as ordinary text | Graph can still reach Gate 3 | Human review of actual test output |
| Deploy agent reports failure as ordinary text | Current success plumbing can still advance | Actual deployment URL, logs and health; do not rely on the final summary alone |
| Slack fails | Warning is logged; Slack failure does not stop the graph | Safe error code, app settings and Linear's gate request |

The four-hour graph timeout wraps `graph.ainvoke`, not initial infrastructure provisioning. The 30-minute wrapper covers ordinary `run_agent` calls; the direct provisioning/branch/PR helper SDK sessions do not all have that same per-session wrapper.

Some Linear helpers log errors and return empty results instead of raising. A pipeline can therefore lose an external comment or state update without treating that API failure as a fatal graph failure. The deployment and bookkeeping success messages should be compared with the external evidence.

## 9. Read the observability views correctly

Use **Mission Control** for the local timeline, stage outputs and waiting gates. It reads Markdown and audit files, streams audit lines through SSE, and makes no provider queries. A filled section indicates recorded output; it does not independently establish that a PR passed CI or a deployed endpoint is healthy.

Use **Linear** to review the request, stage comments and approval instructions. Use **GitHub** for the actual revision, PR diff and test evidence. Use **Vercel/Supabase** for deployed resources and health. LangSmith can add traces when configured, but it is not the execution scheduler or checkpoint store.

`GET /health` proves the FastAPI service responds. `doctor --online` validates selected read-only API operations and the Linear configuration. Neither is an end-to-end application build test; the doctor explicitly does not test Slack message delivery or MCP sessions.

## 10. What is enforced, and what should we improve first?

| Boundary | Enforced by current code | Still depends on instructions or future work |
| --- | --- | --- |
| Trigger scope | Configured team/project, parent issue, status-change event, expected gate | Persistent event deduplication and reliable queueing |
| Stage order | Graph edges and approval interrupts | A structured revision/rework loop after rejection |
| Infrastructure readiness | Presence of `.git` and `package.json` | Independent checks of remote resources, builds and database wiring |
| QA | Review/test sessions complete before Gate 3 | Parsing verdicts, checking exit codes and enforcing required CI checks |
| Deployment success | SDK error results and exceptions can fail a session | Typed deployment outcomes, verified health and rollback |
| Tool behavior | Runtime tool configuration and container permissions | Fine-grained per-role boundaries; skill frontmatter alone is not enforcement |

The highest-value improvements to evaluate in our first trials are:

1. **Structured results and evidence.** Record the commit SHA, test exit status, review verdict and deployment/health result in a schema the graph can validate. Block on failed QA and failed deployment outcomes.
2. **Durable execution and idempotency.** Persist event/job IDs, make provisioning safe to repeat, and reconcile remote actions after a crash. Make notification side effects safe when gate nodes re-enter.
3. **Explicit application routing and recovery.** Associate an application with a repository independently of a ticket title; distinguish initial app creation from feature work; provide a deliberate resume/retry/revise operation.
4. **A stable revision for QA.** Bind review and tests to the same commit and re-run affected checks after test or implementation commits change it.
5. **Controlled infrastructure and delivery.** Decide which resources may be created before spec approval, how Git-linked auto-deploys are handled, and how orphaned resources and failed migrations are recovered.

These are code-review findings and test ideas, not claims that a live application has already failed in those ways. Our existing 53 offline tests cover several important orchestration paths, including rejecting each gate and restoring a paused SQLite checkpoint; they do not establish full live-provider reliability.

## 11. A useful way to watch the first trial

For the Release Card experiment, follow one ticket identifier through each store and pause at each gate:

1. Before starting, confirm that the chosen parent issue is in the configured project and that enabling delivery will not release an unintended run.
2. After moving it to `In Spec`, look for the infrastructure record, six stage sub-issues and the Spec section. Notice that provisioning precedes Gate 1.
3. At Gate 1, compare the spec against the original ticket before moving to `In Arch`.
4. At Gate 2, inspect the concrete file list and subtask order before moving to `In Dev`.
5. During development, correlate sequential subtask events with the actual Git branch and PR.
6. At Gate 3, compare the review and test reports with the PR's current commit and actual test/build results before moving to `In Deploy`.
7. At completion, verify the production URL yourself and compare it with the deployment report and Done status.

Use separate controlled trials to reject a gate or restart while paused. Do not treat moving `Blocked` during an active agent as a tested cancellation mechanism.

## 12. Source reading map

| Question | Read these functions/files |
| --- | --- |
| What events are accepted? | [`webhook_linear`](../orchestrator/api.py), [`TRIGGER_STATES`](../orchestrator/state.py) |
| New run or resume? | [`run_pipeline`](../orchestrator/pipeline.py) |
| What is provisioned before the first gate? | [`create_app_infra`](../orchestrator/pipeline.py) |
| Which stages run next? | [`build_graph`](../orchestrator/graph.py) |
| How does a human approve or reject? | [`gate`](../orchestrator/nodes/gates.py) |
| What does a role receive and return? | [`run_agent`](../orchestrator/agent_runner.py), [role wrappers](../orchestrator/nodes/agents.py) |
| Which tools and settings are loaded? | [`agent_options` and `load_mcp_servers`](../orchestrator/runtime.py) |
| Are developers actually parallel? | [`parse_subtasks`, `decompose`, `dev_parallel`](../orchestrator/nodes/dev.py) |
| How is context retained? | [`init_memory`, `append_memory`](../orchestrator/memory.py), [memory template](../memory/_template.md) |
| How are child issues and board updates handled? | [`linear.py`](../orchestrator/linear.py) |
| What does Done mean in code? | [deploy wrapper](../orchestrator/nodes/agents.py), [`done_handler`](../orchestrator/nodes/terminal.py) |
| How does the dashboard infer state? | [`derive_status`, `snapshot`, `_tail_audit`](../orchestrator/dashboard.py) |
| What behavior has been tested offline? | [`tests/`](../tests/) |

For a first code-reading session, go in this order: **graph → gates → API → pipeline → agent runner → memory → dashboard**. That follows the workflow from its shape to its triggers, execution, persistence and observation.
