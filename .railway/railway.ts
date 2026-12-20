import { readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import {
  bucket,
  defineRailway,
  image,
  project,
  ref,
  service,
  volume,
} from "railway/iac";

const composeDefaults = parseEnv(
  readFileSync(new URL("../deploy/hosted/compose.env.example", import.meta.url), "utf8"),
);
const imagePin = composeDefaults.SECONDSHIFT_IMAGE;
if (!imagePin) throw new Error("Set SECONDSHIFT_IMAGE in the hosted Compose example.");
const releaseImage = image(imagePin);
const gunicorn = "gunicorn --config python:secondshift.config.gunicorn";
const runnerDataPath = "/var/lib/secondshift";
const asSecondShift = "setpriv --reuid=10001 --regid=10001 --clear-groups --no-new-privs";
const sandboxImages = parseEnv(
  readFileSync(new URL("../secondshift/config/runner_images.env", import.meta.url), "utf8"),
);

// The official image runs this script only when the data volume is empty.
// Encode the SQL so shell quoting cannot change psql's backslash commands.
const initSql = readFileSync(
  new URL("../deploy/production/init-postgres.sql", import.meta.url),
  "base64",
);
const databasePassword = {
  generator: '${{secret(64, "0123456789abcdef")}}',
  isSealed: true,
};

// Railway can start pre-deploy commands before Postgres accepts connections.
// Wait for the intended database with its own login, then run migrations once.
function migrate(variable: string, settings = "") {
  const wait = [
    "import os",
    "from psycopg_pool import ConnectionPool",
    `pool = ConnectionPool(os.environ['${variable}'], min_size=1, open=False)`,
    "pool.open(wait=True, timeout=60)",
    "pool.close()",
  ].join("; ");
  const command = `python -c "${wait}" && exec python manage.py migrate --noinput${settings}`;
  return `/bin/sh -ec ${JSON.stringify(command)}`;
}

export default defineRailway(() => {
  const region = "ams";
  const volumeConfig = { region, sizeMB: 500 };
  const postgresData = volume("postgres-data", volumeConfig);
  const database = service("postgres", {
    source: image("postgres:18-bookworm"),
    start: `/bin/sh -ec "echo ${initSql} | base64 -d > /docker-entrypoint-initdb.d/secondshift.sql; exec docker-entrypoint.sh postgres"`,
    volumeMounts: { "/var/lib/postgresql": postgresData },
    env: {
      POSTGRES_PASSWORD: databasePassword,
      APP_DATABASE_PASSWORD: databasePassword,
      RUNNER_DATABASE_PASSWORD: databasePassword,
      CONTROL_DATABASE_URL:
        "postgres://secondshift:${{APP_DATABASE_PASSWORD}}@${{RAILWAY_PRIVATE_DOMAIN}}:5432/secondshift",
      RUNNER_DATABASE_URL:
        "postgres://secondshift_runner:${{RUNNER_DATABASE_PASSWORD}}@${{RAILWAY_PRIVATE_DOMAIN}}:5432/secondshift_runner",
    },
  });
  const artifacts = bucket("artifacts", { region });
  const runnerData = volume("runner-data", volumeConfig);

  // The published runner selects WebSockets when the ingress variable is set.
  // Resolve it inside the container so Railway only needs one sealed credential.
  const ingress = 'export SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN=${SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN:-$SECONDSHIFT_RUNNER_NAMESPACE_TOKEN}';
  const runner = service("runner", {
    source: releaseImage,
    // Railway mounts volumes as root. Fix ownership before dropping privileges.
    start: `/bin/sh -ec "install -d -m 0700 -o 10001 -g 10001 ${runnerDataPath}; ${ingress}; exec ${asSecondShift} ${gunicorn}"`,
    preDeploy: `${asSecondShift} ${migrate(
      "SECONDSHIFT_RUNNER_DATABASE_URL",
      " --settings=secondshift.config.settings.runner",
    )}`,
    volumeMounts: { [runnerDataPath]: runnerData },
    env: {
      ...sandboxImages,
      RAILWAY_RUN_UID: "0",
      HOME: runnerDataPath,
      SECONDSHIFT_SERVICE: "runner",
      SECONDSHIFT_HTTP_BIND: "0.0.0.0:8002",
      SECONDSHIFT_HTTP_PROCESSES: "1",
      SECONDSHIFT_HTTP_TIMEOUT_SECONDS: "180",
      SECONDSHIFT_RUNNER_SANDBOX_BACKEND: "namespace",
      SECONDSHIFT_RUNNER_ALLOWED_HOSTS: "${{RAILWAY_PRIVATE_DOMAIN}}",
      SECONDSHIFT_RUNNER_DATABASE_URL: database.env.RUNNER_DATABASE_URL,
      SECONDSHIFT_RUNNER_SERVICE_TOKEN: { generator: "${{secret(64)}}", isSealed: true },
    },
  });

  const controlEnv = {
    SECONDSHIFT_DATABASE_URL: database.env.CONTROL_DATABASE_URL,
    SECONDSHIFT_RUNNER_SERVICE_URL: "http://${{runner.RAILWAY_PRIVATE_DOMAIN}}:8002",
    SECONDSHIFT_RUNNER_SERVICE_TOKEN: runner.env.SECONDSHIFT_RUNNER_SERVICE_TOKEN,
  };
  const artifactEnv = {
    SECONDSHIFT_ARTIFACT_STORAGE: "s3",
    SECONDSHIFT_ARTIFACT_BUCKET: ref(artifacts, "BUCKET"),
    SECONDSHIFT_ARTIFACT_ENDPOINT_URL: ref(artifacts, "ENDPOINT"),
    SECONDSHIFT_ARTIFACT_REGION: ref(artifacts, "REGION"),
    SECONDSHIFT_ARTIFACT_ADDRESSING_STYLE: "virtual",
    SECONDSHIFT_ARTIFACT_ACCESS_KEY_ID: ref(artifacts, "ACCESS_KEY_ID"),
    SECONDSHIFT_ARTIFACT_SECRET_ACCESS_KEY: ref(artifacts, "SECRET_ACCESS_KEY"),
  };

  const web = service("web", {
    source: releaseImage,
    start: gunicorn,
    preDeploy: migrate("SECONDSHIFT_DATABASE_URL"),
    healthcheck: "/-/health/up/",
    env: {
      ...controlEnv,
      ...artifactEnv,
      PORT: "8000",
      SECONDSHIFT_SERVICE: "web",
      SECONDSHIFT_PUBLIC_URL: "https://${{RAILWAY_PUBLIC_DOMAIN}}",
      SECONDSHIFT_HTTP_TIMEOUT_SECONDS: "300",
      SECONDSHIFT_TRUSTED_PROXY_COUNT: "1",
      SECONDSHIFT_SECRET_KEY: { generator: "${{secret(64)}}", isSealed: true },
      // 43 base64url characters with padding decode to a 32-byte Fernet key.
      SECONDSHIFT_RAILWAY_ENCRYPTION_SEED: {
        generator: '${{secret(43, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")}}',
        isSealed: true,
      },
      SECONDSHIFT_ENCRYPTION_KEY: "${{SECONDSHIFT_RAILWAY_ENCRYPTION_SEED}}=",
    },
  });

  const sharedKeys = {
    SECONDSHIFT_SECRET_KEY: web.env.SECONDSHIFT_SECRET_KEY,
    SECONDSHIFT_ENCRYPTION_KEY: web.env.SECONDSHIFT_ENCRYPTION_KEY,
  };
  const gateway = service("gateway", {
    source: releaseImage,
    start: gunicorn,
    env: {
      ...controlEnv,
      ...sharedKeys,
      SECONDSHIFT_SERVICE: "gateway",
      SECONDSHIFT_HTTP_BIND: "0.0.0.0:8001",
      SECONDSHIFT_ALLOWED_HOSTS: "${{RAILWAY_PRIVATE_DOMAIN}}",
      SECONDSHIFT_HTTP_GRACEFUL_TIMEOUT_SECONDS: "600",
      // The API-key path needs no artifact access from the gateway.
      SECONDSHIFT_ARTIFACT_STORAGE: "filesystem",
    },
  });

  const worker = service("worker", {
    source: releaseImage,
    start: "python manage.py run_dbos_worker",
    deploy: { sleepApplication: false },
    env: {
      ...controlEnv,
      ...artifactEnv,
      ...sharedKeys,
      SECONDSHIFT_SERVICE: "worker",
      SECONDSHIFT_PUBLIC_URL: web.env.SECONDSHIFT_PUBLIC_URL,
      SECONDSHIFT_MODEL_GATEWAY_URL: "http://${{gateway.RAILWAY_PRIVATE_DOMAIN}}:8001",
    },
  });

  return project("secondshift", {
    variables: {
      ignore: [
        "runner/SECONDSHIFT_RUNNER_NAMESPACE_TOKEN",
        // Preserve a separate credential on existing deployments.
        "runner/SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN",
      ],
    },
    resources: [web, gateway, worker, runner, database, postgresData, artifacts, runnerData],
  });
});
