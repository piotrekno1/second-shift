# Skills

[README](../README.md) · [Repository jobs](jobs.md) · [Repository configuration](repository-configuration.md)

A job runs one skill: a folder with a `SKILL.md` and the files beside it.
This page covers where a job's skill can come from and how to keep it up to
date. For the fields themselves, see
[repository configuration](repository-configuration.md).

## Where a skill comes from

A job's skill can be:

- **Written in this repository.** Point `skill` at its `SKILL.md`. See
  [your first job](jobs.md#your-first-job).
- **Installed with a package manager.** The tool copies the skill into this
  repository and you commit it. See
  [install skills with a package manager](#install-skills-with-a-package-manager).
- **Read from another repository.** `skill_source` names the repository and a
  commit. SecondShift fetches the skill at sync. See
  [skills from another repository](repository-configuration.md#skills-from-another-repository).

In each case a run uses the files at a fixed commit. Nothing changes what runs
until someone commits a change.

## Find a skill

- [Explore](explore.md) lists skills we have tested. You can try one on your
  repository and schedule it from there.
- The [skill catalogue](../examples/README.md) has example skills with their
  manifests.
- Any `SKILL.md` on GitHub can run once as a task. See
  [try a skill from GitHub](tasks.md#try-a-skill-from-github).

## Install skills with a package manager

Skill package managers install skills from other repositories into this one.
Examples are the [`skills` CLI](https://github.com/vercel-labs/skills)
(`npx skills add`) and [APM](https://microsoft.github.io/apm/). Commit the
installed folder and point `skill` at its `SKILL.md`:

```yaml
version: 1
jobs:
  docs-review:
    name: Review docs
    skill: .agents/skills/docs-review/SKILL.md
    schedule: "0 9 * * 1"
```

Runs use the files in the commit SecondShift syncs.

Sync reads only committed files. Some tools add the installed folder to
`.gitignore`. Remove it from there, or use `skill_source` instead.

## Keep skills up to date

For an installed skill, run the tool's update command and commit the result.

For a skill read through `skill_source`, change `ref` to the newer commit.
[Renovate](https://docs.renovatebot.com/) can open that pull request for you
when the skill's branch moves. Add a custom manager to `renovate.json`. This
one follows `main` in each skill repository:

```json
{
  "customManagers": [
    {
      "customType": "regex",
      "managerFilePatterns": ["/(^|/)\\.secondshift\\.yaml$/"],
      "matchStrings": [
        "repository:\\s*(?<depName>[\\w.-]+/[\\w.-]+)\\s+ref:\\s*(?<currentDigest>[0-9a-f]{40})"
      ],
      "datasourceTemplate": "git-refs",
      "packageNameTemplate": "https://github.com/{{{depName}}}",
      "currentValueTemplate": "main"
    }
  ]
}
```

The pattern expects `ref` on the line after `repository`, as in the
[`skill_source` example](repository-configuration.md#skills-from-another-repository).
Renovate needs read access to a private skill repository.

Either way, the update arrives as a commit or pull request you can review
before it runs.
