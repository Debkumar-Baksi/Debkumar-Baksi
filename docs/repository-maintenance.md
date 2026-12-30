# Centralized README maintenance

The scheduler in `.github/workflows/repository-maintenance.yml` discovers
public repositories owned by `Debkumar-Baksi`, skips forks, archived and
private repositories, and dispatches at most one changed repository per daily
run. New repositories and repositories without a README are prioritized; the
scheduler alternates priority and older backlog work. Successful work is
fingerprinted in Actions cache so unchanged repositories are skipped before
Copilot inference. Dry-run fingerprints are tracked separately and never mark a
repository as production-processed.

The Agentic Workflow worker in
`.github/workflows/repository-maintenance-worker.md` uses GitHub Copilot
inference through the Copilot CLI engine. It checks out a validated public
target, scans text files for likely credentials, gives the agent read-only
access, and limits published changes to the root `README.md`. Production
changes are opened as draft pull requests. A dry run uploads a downloadable
README preview and does not write to the target repository.

## Required Actions secrets

Add these repository secrets under **Settings → Secrets and variables →
Actions**:

- `REPOSITORY_MAINTENANCE_TOKEN`: a fine-grained personal access token owned by
  `Debkumar-Baksi`. Select **All repositories** so future repositories are
  included. Grant **Metadata: Read**, **Contents: Read and write**, and
  **Pull requests: Read and write**. The token is used only by the trusted
  scheduler for discovery, by the pre-agent checkout/validation steps, and by
  the isolated safe-output job that opens pull requests. It is not passed to
  the Copilot agent.
- `COPILOT_GITHUB_TOKEN`: a separate fine-grained personal access token for
  Copilot inference. Grant only the account permission **Copilot Requests:
  Read**. Do not grant repository write permissions to this token.

The scheduler dispatches the worker with its scoped `GITHUB_TOKEN` and requires
the repository's Actions setting **Workflow permissions** to allow the
workflow to dispatch another workflow (the workflow declares `actions: write`).
No separate Actions token is required.

## Test before enabling the schedule

1. Open **Actions → Repository maintenance scheduler → Run workflow**.
2. Select the default branch, enter one public owned repository as
   `Debkumar-Baksi/repository`, and leave **dry_run** checked.
3. Review the scheduler and worker run results. Download and inspect the
   `README-preview` artifact from the worker run. The dry run must not create a
   pull request or modify the target repository.
4. To test pull-request creation, run the scheduler manually with the same
   repository and explicitly uncheck **dry_run**. Review the resulting draft
   pull request; do not merge it until its claims and commands are accurate.
5. Only after a successful dry run is reviewed, set the Actions variable
   `REPOSITORY_MAINTENANCE_ENABLED` to `true` to allow the daily scheduler to
   dispatch production work.

After this migration is merged, delete the unused `MODEL_API_KEY` secret and
the `MODEL_API_BASE_URL` and `MODEL_NAME` variables in **Settings → Secrets and
variables → Actions**. The workflow no longer reads them. Leave
`REPOSITORY_MAINTENANCE_ENABLED` unset until the dry run has been reviewed.

Copilot usage is charged against the account's Copilot plan and its model
allowances; exact quotas depend on the subscription and selected model and are
not available to this workflow. Automatic operation is limited to one worker
per day and eight agent turns per worker. The worker uses Agentic Workflows'
cost-oriented Copilot model routing and built-in retry/credit guardrails.
Manual dry runs also consume Copilot usage. No Gemini, OpenAI-compatible API,
or separate model-provider key is used.
