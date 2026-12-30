# Monitoring coverage

Use the [skill](.agents/skills/monitoring-coverage-review/SKILL.md) to investigate a repository
and report actionable findings without changing files or service state.

## Evidence and setup

Alert definitions, notification routing, runbooks, and concrete repository failure paths. A baseline or rule history is needed to establish changes.

Use monitoring configuration committed in the repository, or connect your monitoring service and declare its exact read operations. Without rule history, the skill reviews current coverage and explicitly avoids claims about removed alerts.

## Suggested schedule

Mondays at 09:00 UTC. Reviews the preceding seven days. Remove `schedule` for manual use only.

**Begin with a manual run, check its findings and coverage, then add its
schedule if useful.** The skill has not been trialed against a live monitoring service.

## Use in another project

1. Copy this example's `.agents/skills/monitoring-coverage-review` into your repository's
   `.agents/skills`, and merge this example's `.secondshift.yaml` into your root
   manifest without `schedule`. Copy the actual example directory, not the discovery symlink from
   this repository's root `.agents` directory. Commit the files.
2. Connect a model provider and choose a default model. Configure and declare
   any service access described above. Connection endpoints and credentials
   belong in SecondShift, never in the manifest or skill.
3. Import or resync the repository, approve the requested access, and choose
   **Run now**. Review findings and coverage before enabling the proposed
   schedule. Adjust `schedule` and `timezone` for your team.

For local coding-agent use, copy the same skill and request it explicitly with
scope and available evidence. Use that agent's approved tools. Installing a
skill does not grant access. The skill returns a report and leaves delivery to
its host. See [repository configuration](../../docs/repository-configuration.md)
for connections, schedules, and optional webhook delivery.

## Use in this repository

The canonical skill lives in this example. Root `.agents/skills/monitoring-coverage-review`
is a relative symlink for agent discovery. Root jobs reference canonical example
paths directly. A sample's schedule starts once its manifest is merged. Access
still needs approval.

This sample is not registered in the root manifest.
