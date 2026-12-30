# GitHub repository access

SecondShift reads repositories and syncs their committed `.secondshift.yaml`
files and skills through a GitHub App or a fine-grained personal access token.
Both are separate from GitHub sign-in.

The App is the better choice for a team. Each step gets its own short-lived
token, limited to one repository and to the access that step needs. A token
suits a single machine, or an organization where you cannot install the App.
See [Use a personal access token](#use-a-personal-access-token).

## Create the App

Each SecondShift server has its own App. Create it from the dashboard:

1. Open **Repositories → Connect GitHub**. Enter an organization to create the
   App there, or leave the field empty to create it on your own account.
2. Choose **Create GitHub App**. On GitHub, change the name if you like and
   confirm.
3. GitHub asks where to install the App. Select the repositories SecondShift
   should read, then import one.

The button shows to workspace owners while the server has no App. All workspaces
share the App, so if several teams use the server, create it before inviting
them. To create it in an organization, you must be allowed to manage its GitHub
Apps.

SecondShift fills in the addresses from `SECONDSHIFT_PUBLIC_URL` and saves the
App's credentials encrypted in its database. Web and worker use them at once,
with nothing to copy and no restart. The App asks for every permission
SecondShift's features can use, so you don't have to edit it later:

- **Contents**, **Pull requests**, **Issues** and **Commit statuses: Read and write**.
- **Actions: Read-only**.

Write access is used only where an owner allows it, and each token carries only
what its step needs.

When the public address starts with `https://`, the App also sends
[pull request events](#receive-pull-request-events). GitHub cannot reach
`localhost`, so an App created there has no webhook. Once the server has a public
HTTPS address, [replace the App](#replace-the-app) to get one.

The App can only be installed on the account that owns it. To install it on other
accounts too, such as your own and an organization's, open its settings on GitHub
and choose **Advanced → Make public**.

If something goes wrong on GitHub, you come back to **Connect GitHub**, which says
what to do. When an organization's owner must approve the App first, connect
again after they have.

### Change a key or secret

You don't need a new App for this. For an App created from the dashboard:

1. In the App's settings on GitHub, generate a new private key and client secret.
   If the App has a webhook, set a new webhook secret too. SecondShift never
   shows the saved ones.
2. Set all the [`SECONDSHIFT_GITHUB_APP_*` variables](#configure-secondshift) on
   web and worker, including `SECONDSHIFT_GITHUB_APP_WEBHOOK_SECRET` if the App
   has a webhook. The App's settings on GitHub show its ID, slug and client ID.
3. Restart web and worker, and check that a repository syncs. Then delete the old
   key and client secret on GitHub.

The settings win over the saved App. It is still the same App, so its
repositories stay connected.

### Replace the App

Every repository that uses the App, in every workspace, stops syncing until you
move it to the new one.

1. Delete the App on GitHub.
2. Delete it in the Django admin at `/-/admin/` under **GitHub Apps**. The admin
   needs a staff account, which `python manage.py createsuperuser` makes.
3. [Create a new one](#create-the-app) and install it.
4. In each workspace, connect GitHub, then choose **Use the App** next to each
   repository. Its jobs, approvals and settings stay.
5. Disconnect the old GitHub account under **Connections**.

An App you set up by hand cannot be moved into the database, and keeps working
from its settings.

## Register the App

These steps set up an App by hand. You need them only to manage the credentials
yourself. When the settings below are present, they win over an App created in
the dashboard, and the button is hidden.

Register an App under your GitHub account or organization in **Settings →
Developer settings → GitHub Apps → New GitHub App**.

- Homepage URL: your public SecondShift HTTPS address.
- Callback URL: `https://secondshift.example.com/github/callback/`.
- Enable **Request user authorization (OAuth) during installation**.
- Leave the setup URL empty. Installation uses the authorization callback.
- Leave webhooks disabled unless you want to [receive pull request events](#receive-pull-request-events).
  Repository sync still uses polling.
- Repository permissions: **Contents: Read-only**. GitHub includes metadata read
  access automatically. No organization or account permissions are needed.
  For draft pull requests, see [below](#draft-pull-requests). For GitHub tools
  in jobs, see [GitHub tools](#github-tools).
- Choose whether installation is limited to your account or available to others.

Generate a client secret and a private key. Record the App ID, URL slug, and
client ID. GitHub's [registration guide](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app)
explains these options.

## Configure SecondShift

Set these variables on **web and worker only**, using private environment files
or your deployment's secret manager:

```dotenv
SECONDSHIFT_GITHUB_APP_ID=123456
SECONDSHIFT_GITHUB_APP_SLUG=your-secondshift-app
SECONDSHIFT_GITHUB_APP_CLIENT_ID=Iv1.example
SECONDSHIFT_GITHUB_APP_CLIENT_SECRET=replace-with-client-secret
SECONDSHIFT_GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\n...\n-----END RSA PRIVATE KEY-----"
```

The private key accepts literal `\n` escapes or real newlines. Keep it out of Git.
`SECONDSHIFT_PUBLIC_URL` must match the public origin used in the callback URL.
Existing GitHub login OAuth credentials are independent of these App credentials.

The web process imports repositories through the internal runner API. Newly
generated container role files include its runner URL/token. For existing role
files, copy `SECONDSHIFT_RUNNER_SERVICE_URL` and
`SECONDSHIFT_RUNNER_SERVICE_TOKEN` from `worker.env` into `web.env`. Keep the
runner API private. Neither web nor worker needs the Docker socket or runner DB.

Imports run in the worker, so the web request returns at once. Set
`SECONDSHIFT_HTTP_TIMEOUT_SECONDS=180` for runner. Restart web, worker, and
runner after updating their settings. When you also update SecondShift, follow
[Update and back up](production-deployment.md#update-and-back-up). The Compose
files from this release on run the migrations for you. Without them, run both
of these before starting the updated services:

```bash
python manage.py migrate
python manage.py migrate --settings=secondshift.config.settings.runner  # on the runner
```

## Connect and run

1. As a workspace owner, open **Repositories → Connect GitHub**.
2. Authorize your GitHub user. If no installation exists, SecondShift sends you
   to install the App. Select only the repositories it should read. Use
   **Manage access** to install it for another account or change repository access
   on an existing installation.
3. Back in SecondShift, choose a repository and branch using the searchable
   selectors. Its default branch is selected automatically.
4. Import it. The committed manifest and every referenced skill must be valid.
   Its jobs start active, so schedules begin right away.
5. Connect a model provider and any required services, and review job
   capabilities. Start a manual run and verify its report, artifacts, and
   delivery. **Pause job** stops a job you are not ready to run.

Only installations returned by GitHub for the authorizing user are linked to the
current workspace. A callback's installation ID is never treated as proof.
Available repositories are listed from those installations. Repository import
requires a workspace owner. Owners and admins can resync afterward.

**Resync** asks the worker to fetch the selected branch again. Active repositories with automatic
sync turned on are checked every 300 seconds by the worker. Set
`SECONDSHIFT_REPOSITORY_SYNC_INTERVAL_SECONDS` to change this interval. Set it to `0` to
disable polling. Changed capabilities continue through the existing approval
process. A failed sync preserves the last good revision and appears in repository
validation. It does not silently replace a working job definition.

## Receive pull request events

Jobs with a [GitHub pull request trigger](repository-configuration.md#github-pull-request-triggers)
start in one of two ways:

- **By webhook**, within seconds. This needs the GitHub App and a public HTTPS
  address.
- **By checking GitHub**, every 300 seconds. SecondShift does this for a personal
  access token, and for an App without a webhook, such as on `localhost`. There is
  nothing to set up. The token or App needs **Pull requests: Read-only**. Change the
  interval with `SECONDSHIFT_REPOSITORY_SYNC_INTERVAL_SECONDS`. `0` turns this off
  too.

The job page says which one applies, and why GitHub could not be read if a check
fails.

### Set up the webhook

An App [created from the dashboard](#create-the-app) on a public HTTPS address
is ready. Only step 3 is left. One created on `localhost` has no webhook, and a
webhook secret in the environment does not add one.
[Replace the App](#replace-the-app) to get one. For an App you registered by hand:

1. In the GitHub App settings, grant **Pull requests: Read-only** (or keep
   **Read and write** for drafts or [comments](#pull-request-comments)). Subscribe to **Pull request**
   events and approve the permission change on existing installations.
2. Enable the App webhook with URL
   `https://secondshift.example.com/api/triggers/github`. Set a webhook
   secret and set the same value as
   `SECONDSHIFT_GITHUB_APP_WEBHOOK_SECRET` on the SecondShift web process.
   Restart the web process after changing the setting.
3. Declare a [GitHub pull request trigger](repository-configuration.md#github-pull-request-triggers)
   on each job that should run. The job page says if something is missing.

## Check access

On **Connections**, choose **Check access** in a GitHub connection's menu. It
checks three things:

- The credential still works. For a token, this also refreshes its expiry date.
- Every added repository is still reachable.
- What each feature can do:
  - **Sync** needs read access to Contents.
  - **GitHub tools** need read access to Pull requests, Issues, Actions and
    Commit statuses.
  - **Draft pull requests** need write access to Contents and Pull requests.
  - **Issues** need write access to Issues.
  - **Pull request comments** need write access to Pull requests.
  - **Review statuses** need write access to Commit statuses.

For the App, SecondShift reads the installation's permissions. For a token, it
makes one read request per permission. A token's write access cannot be checked
without writing, so it is checked on the first write, such as opening an issue.

Each gap links to the page on GitHub that fixes it. The worker checks each
GitHub connection once a day, and right away when a sync fails.

## Credentials and limitations

For each sync, checkout or check, SecondShift creates one short-lived
installation token, limited to the repository and to read-only contents. Tokens
stay in trusted source-fetching processes. When a run starts, the worker sends the runner a snapshot of the
files at the run's recorded commit. The snapshot holds no Git history and no
credentials. See [repository data flow](architecture.md#repository-data-flow). GitHub's
[installation authentication guide](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation)
describes token permissions and expiry.

## Draft pull requests

Tasks can open draft pull requests when an owner allows it for a repository.
For this, the App needs two more repository permissions:

- **Contents: Read and write**, to push the `secondshift/run-<id>` branch.
- **Pull requests: Read and write**, to open the draft.

Do not grant **Workflows**. Without it, GitHub refuses any push that changes
`.github/workflows`. Changes to scripts and tests can still affect CI. After you change
the App's permissions, each installation owner must accept them on GitHub.

Only publishing asks for a write token. It is scoped to one repository and
used for one push and one request. Syncs and checkouts stay read-only.

## Issues

Jobs that set `open_issues` can open the issues their agent proposes, when an
owner turns on **GitHub writes** for the repository. For this, the App needs one more
repository permission:

- **Issues: Read and write**, to search open issues and open new ones. Jobs
  that set `approved_issues` also comment on an issue they hand back and
  change its labels.

Opening issues asks for a token limited to the run's repository and to issues.
It is used after the run and never reaches the sandbox or the model.

## Pull request comments

Jobs that set
[`comment_on_pull_request`](repository-configuration.md#comment-on-the-pull-request)
can post their review on the pull request and its changed lines, when an owner turns on **GitHub writes**
for the repository. For this, the App needs **Pull requests: Read and write**.

Commenting asks for a token limited to the run's repository and to pull requests,
so it cannot change code or issues. SecondShift updates only comments GitHub says
the App posted. With a personal access token, the comments come from its owner,
and only the owner's are updated. The token is used after the run and never reaches the sandbox or
the model.

## Review statuses

Reviews that are posted as comments also show with the pull request's checks, as a
[commit status](repository-configuration.md#see-the-review-with-the-checks). For
this, the App needs **Commit statuses: Read and write**. An App created before this
feature has read access only. Change it in the App's settings on GitHub, and have
each installation owner accept it. Without it, reviews still run and are posted.

With the App, setting a status asks for a token limited to one repository and to
commit statuses. A personal access token can't be narrowed, so it is used with all
the permissions its owner gave it. Neither reaches the sandbox or the model. GitHub
does not limit the permission to one status name, so whoever holds the App's private
key or the token could also set a status that a branch requires before merging.

## Disconnect a repository

Disconnecting the source connection blocks future syncs and new run checkouts.
Removing repository access or uninstalling the App is detected by the next sync,
validation, or run checkout. Already running sandboxes can finish their pinned
checkout. Reinstall/re-authorize through **Connect GitHub** to reconnect.

## GitHub tools

Jobs read pull requests, commits and Actions runs through the GitHub MCP
connection. On **Connections**, choose **Add connection**, then **GitHub**, and
keep **Use each repository's GitHub connection**. This adds the `github`
binding. No token is stored on it. Each tool call gets
a read-only token for the run's repository alone, from the App installation or
token the repository was added with. The token never enters the sandbox.

With the App, add these repository permissions:

- **Pull requests: Read-only**, or read and write if you also open drafts.
- **Actions: Read-only**, for CI runs and job logs.
- **Commit statuses: Read-only**, or read and write to show
  [review statuses](#review-statuses).
- **Issues: Read-only**, for issue tools, or read and write if jobs open issues.

A tool token asks only for the permissions the installation granted, and only
for read access. A permission the App lacks fails just the tools that need it.

GitHub enforces the one-repository limit for private repositories. Any token
can read a public repository, so for those SecondShift's own argument checks
keep each job on its repository. Repositories added from a local folder have no
GitHub connection to borrow. Connect GitHub tools for them with their own
fine-grained token instead.

Installing the App does not connect GitHub tools. An owner connects them, and
each job's request goes through the usual approval. **Disconnect** blocks jobs
that name `github` and leaves repository access as it is. **Check access** on a
repository connection shows whether the tools' permissions are granted.

## Use a personal access token

On **Repositories**, choose **Connect GitHub**, then paste a
[fine-grained personal access token](https://github.com/settings/personal-access-tokens/new)
under **Personal access token**. SecondShift refuses classic tokens, because
they reach every repository you can.

The **Create a fine-grained token on GitHub** link opens GitHub's form with the name,
a 90-day expiry and the read-only permissions filled in. You only choose the
repositories. A second link fills in write access for draft pull requests.

Give the token only the repositories SecondShift should use, and these
repository permissions:

- **Contents: Read-only**, to import and sync.
- **Pull requests**, **Issues**, **Actions** and **Commit statuses: Read-only**,
  for GitHub tools.
- **Contents** and **Pull requests: Read and write**, for draft pull requests.
  Do not grant **Workflows**, for the reason given above.
- **Issues: Read and write**, for jobs that open issues.
- **Commit statuses: Read and write**, to show [review statuses](#review-statuses).

GitHub checks the token before it is saved. It is stored encrypted and never
returned to the browser or put in a sandbox. Its expiry date shows on
**Connections**, with a warning two weeks before. Choose **Replace token** on
the connection and paste a new token for the same GitHub account. Regenerating
the token on GitHub keeps its repositories and permissions. Its repositories in
SecondShift keep working.

To move to the App later, [connect it](#connect-and-run) and choose **Use the App**
next to each repository. Its jobs, approvals and settings stay. Then disconnect
the token on **Connections**.

A token works differently from the App:

- [GitHub pull request triggers](#receive-pull-request-events) check GitHub every few
  minutes instead of getting events, so reviews start later.
- One token does everything it was given. SecondShift cannot narrow it per
  step, so a token that can write is also the one used to read.
- Pushes, draft pull requests and issues appear as the token's owner, and GitHub does
  not let you approve your own pull request.
- Pull requests, issues and commits do not mention SecondShift unless you turn
  on [attribution](#attribution).
- API calls count against the owner's hourly GitHub limit.
- When the owner loses access to a repository, or the token expires, its syncs
  and runs stop until a new token is added.

## Attribution

Commits are authored by the account that pushes them. That is the App's bot,
such as `secondshift-acme[bot]`, or the token's owner. GitHub credits that
account on the pull request and in the contributors list.

Attribution is on for the App and off for a token, because a token posts as a
person. To change it, open the connection's menu on **Connections** and choose
**Mention SecondShift** or **Don't mention SecondShift**.

- When it is on, the branch is named `secondshift/run-<id>`. Pull request and
  issue descriptions end with a line naming the run, its commit and its job. The
  run links to its page when `SECONDSHIFT_PUBLIC_URL` is reachable from other
  machines. On `localhost` it is named only. The line also links the job's
  skill, at the commit the run used, and so does a review comment. A one-off task
  gets neither a name nor a skill link. Commits carry
  a `SecondShift-Run` trailer, a `SecondShift-Job` trailer for jobs, and a `Co-authored-by`
  trailer for the `secondshift-bot` account. GitHub then lists SecondShift
  among the repository's contributors once a commit merges. A squash merge
  keeps the trailer.
- When it is off, nothing names SecondShift. The branch uses the pull request
  title and run ID, such as `weekly-docs-review-42`. The description uses the
  report and the commit message uses the title. When CI waits, the description
  includes a note and the commit message includes `[skip ci]`.

Repository sync uses polling, not webhooks. Each sync fetches only new
commits into a mirror kept by SecondShift. A run's files may be up to 64 MiB
compressed, 1 GiB unpacked and 200,000 files. Git LFS objects and submodule
contents are not downloaded. Repository renames require a new import so
existing capability approvals cannot silently change scope.

### Fixing an inline finding

A review job can offer a link that starts a fixing task after an owner or admin
confirms it. Drafts target the reviewed pull request's branch. The GitHub App needs
**Contents** and **Pull requests** write access, and **GitHub writes** must be on.
See [request a fix from a finding](repository-configuration.md#request-a-fix-from-a-finding).
