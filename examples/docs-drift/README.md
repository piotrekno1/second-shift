# Documentation drift

Find links, paths, commands, and settings in your docs that no longer match the
repository. This example needs only a model provider. It reads the repository
in the offline sandbox and connects to nothing else. The job sets `history: 1`,
so each run reads the previous report and marks drift as new, still open, or
fixed. It can also [open a draft pull request](#open-a-draft-pull-request) with
the clear fixes.

Each run checks the links and names in every document, and reads a few guides
closely, about 6,000 words. It saves which guides it has read, and the next run
takes others. Without `history`, every run starts with the same guides.

## Try it

1. Copy this directory's `.secondshift.yaml` and `.agents/skills/docs-drift`
   into the root of your repository and commit them. If the repository already
   has a `.secondshift.yaml`, add the `docs-drift` job to it. SecondShift's own
   root manifest already includes this job.
2. In SecondShift, connect a model provider and choose its default model.
3. On **Repositories**, add your repository, or resync it if it is already
   there. The job appears on **Jobs**.
4. Open the job and choose **Run now**. The run page shows each step and the
   report when it finishes.

The job starts active and runs every Monday at 08:00 UTC. Change `schedule`
and `timezone` to suit you, or remove `schedule` to run it only with
**Run now**.

## Open a draft pull request

With a GitHub connection, the job can fix clear drift, such as a broken link or
an old default, in a draft pull request. It edits documentation files only, and
lists anything uncertain in the description. A draft has at most 10
edits, unless one wrong value appears in more places than that. Later runs fix the
rest. Add this to the job:

```yaml
    open_pull_request: true
    requires:
      mcps:
        - binding: github
          tools:
            - search_pull_requests
          required: false
```

Approve the job's access if required, and have an owner turn on **GitHub writes** in the
repository's settings. The job uses `search_pull_requests` to find its last
draft. While that one is open, or without the tool, a run only reports, so
drafts don't pile up. See
[draft pull requests](../../docs/repository-configuration.md#draft-pull-requests).

## Get the report somewhere else

To receive the report in chat or another service, add a webhook connection and
a `notify` entry to the job:

```yaml
    notify:
      - binding: docs-reports
        required: false
```

Then approve the job's notification access if required. See
[Deliver reports to a webhook](../../docs/repository-configuration.md#deliver-reports-to-a-webhook) for the details.

## Make it yours

The skill is plain Markdown and one script. Edit `SKILL.md` to change what it
checks or how the report reads. `scripts/docs_inventory.py` does the mechanical
checks first, so the model spends its calls on the candidates it lists. Commit
and resync after a change. Every run records the commit it used.
