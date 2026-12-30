# Release readiness

Use the [skill](.agents/skills/release-readiness-review/SKILL.md) to investigate a repository
and report actionable findings without changing files or service state.

## Evidence and setup

An explicit release target, baseline, rollout instructions, and the relevant repository changes.

Keep a changelog with an unreleased section, or commit a release plan that names the target and baseline. You can also start a task with this skill and name them in its input. External release plans need a separately declared, approved read connection. Without release scope, the skill reports the limitation and checks current documentation for concrete inconsistencies.

## When to run

Run before a planned release with an explicit target and baseline. This sample
is intentionally manual: a weekly timer cannot identify the release you intend
to ship. If your team maintains an upcoming release plan, you can add a schedule.

**Begin with a manual run, check its findings and coverage, then add its
schedule if useful.**

## Use in another project

1. Copy this example's `.agents/skills/release-readiness-review` into your repository's
   `.agents/skills`, and merge this example's `.secondshift.yaml` into your root
   manifest. Copy the actual example directory, not the discovery symlink from
   this repository's root `.agents` directory. Commit the files.
2. Connect a model provider and choose a default model. Configure and declare
   any service access described above. Connection endpoints and credentials
   belong in SecondShift, never in the manifest or skill.
3. Import or resync the repository, approve the requested access, and choose
   **Run now**. Review findings and coverage before adding a cron `schedule`
   and IANA `timezone`. This sample is manual by default.

For local coding-agent use, copy the same skill and request it explicitly with
scope and available evidence. Use that agent's approved tools. Installing a
skill does not grant access. The skill returns a report and leaves delivery to
its host. See [repository configuration](../../docs/repository-configuration.md)
for connections, schedules, and optional webhook delivery.

## Use in this repository

The canonical skill lives in this example. Root `.agents/skills/release-readiness-review`
is a relative symlink for agent discovery. Root jobs reference canonical example
paths directly. A sample's schedule starts once its manifest is merged. Access
still needs approval.

This repository already declares this job for manual use in its root manifest.
