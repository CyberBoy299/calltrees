# Deploying calltrees on OpenShift

Two deployments, because they are two different things: a Python service that
holds jobs in memory and talks to your CDR providers, and a bundle of static
files. They scale differently, they fail differently, and they are rebuilt on
different days.

```
  browser ──▶ Route: calltrees ─────────▶ calltrees-frontend  (nginx, :8080)
        └───▶ Route: calltrees-backend ─▶ calltrees-backend   (uvicorn, :8000)
                                                   │
                                                   ├── ConfigMap calltrees-config → /app/config
                                                   └── your CDR providers
```

The browser talks to **both** Routes: the UI is served from one, and it calls
the API on the other. The alternative — one Route, with nginx proxying `/api`
— is one environment variable away and is described at the bottom.

**Two ways to do it, and they produce the same thing.** If you have not used
OpenShift before, use the web UI walkthrough directly below: it clicks through
the whole deployment and explains each word as it comes up. If you are at home
with `oc`, skip to [From the command line](#from-the-command-line).

---

# Never used OpenShift? Do it in the web UI

This half of the page assumes nothing. It uses only the **OpenShift web UI** —
the site you log into in a browser and click around in — and no typing of
commands at all. (OpenShift's own documentation calls it the "web console",
which is confusing, because it is a UI rather than a console. Same thing.)

Two different UIs get mentioned below, so they are always named in full: the
**OpenShift web UI** is the cluster's, and the **calltrees UI** is the page
this app puts in front of you at the end.

The command-line version of the same deployment is further down; you do not
need it.

## What you are about to build, in plain words

You are going to end up with two little programs running in the cluster and two
web addresses pointing at them.

| Word you'll see | What it actually is |
|---|---|
| **Project** | A folder for your stuff, so it does not mix with anyone else's. |
| **Image** | A frozen copy of a program with everything it needs to run. You will make two: one for the backend, one for the calltrees UI. |
| **Build** | The machine that turns your source code into an image. |
| **Deployment** | The thing that keeps your program running: if it dies, this starts it again. |
| **Pod** | One running copy of your program. A Deployment makes pods. |
| **Service** | A stable name for your pods *inside* the cluster. |
| **Route** | A public web address for your program, so a browser outside the cluster can reach it. |
| **ConfigMap** | A file you hand to your program without putting it inside the image. Ours holds `providers.json`. |

calltrees is **two programs**, so you do most steps twice:

- **calltrees-backend** — does the work: fetches call records, builds the trees.
- **calltrees-frontend** — the web page you look at. It calls the backend.

## Before you start

You need three things:

1. A login to the OpenShift web UI, and permission to create things.
2. The URL of a Git repository holding this code, that **the cluster itself can
   reach** (an internal GitLab/Gitea is fine; so is GitHub if the cluster has
   internet). The cluster clones the code itself — you do not upload anything.
3. Your own `providers.json`, the file that says which CDR services to query.
   Copy `backend/config/providers.example.json`, edit it, keep it open in a
   text editor — you will paste it in step 2.

> The shipped `local-sample` provider will **not** work in the cluster. It
> reads a file from `mocks/`, which is deliberately not inside the image. Use a
> `providers.json` naming your real services.

## Step 1 — Make a project

1. Log into the OpenShift web UI.
2. Top-left, there is a dropdown that says **Administrator** or **Developer**.
   Choose **Developer**.
3. In the **Project** dropdown at the top, click **Create Project**.
4. Name it `calltrees`. Click **Create**.

Everything you do from now on lands in this project.

## Step 2 — Put your config in the cluster

The backend needs `providers.json`. It is not in the image, so you hand it over
as a ConfigMap.

1. In the left menu, click **ConfigMaps**.
2. Click **Create ConfigMap**.
3. If you get a form: set **Name** to `calltrees-config`, then add one key —
   key `providers.json`, value = the entire contents of your file.
4. If you get a YAML editor instead, replace what is there with this, and paste
   your file where it says so. **The indenting matters**: every line of your
   JSON must sit four spaces in from the left.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: calltrees-config
data:
  providers.json: |
    {
      "providers": {
        ... paste your file here, keeping this indentation ...
      }
    }
```

5. Click **Create**.

Optional extras — `scoring.json`, `identity.json`, `transcripts.json`,
`llm.json` — are more keys in the same ConfigMap. Leave them out and those
features are simply off.

## Step 3 — Build and run the backend

1. Left menu → **+Add**.
2. Click the **Import from Git** tile.
3. **Git Repo URL**: paste your repository URL.
4. Click **Show advanced Git options**. In **Context dir**, type:

   ```
   /backend
   ```

   This is the important one. The repository holds two programs; the context
   dir says "build the thing in this folder". Get it wrong and the build fails
   or builds the wrong half.
5. Under **Import Strategy** OpenShift should detect **Dockerfile** by itself.
   If it did not, click **Edit Import Strategy**, choose **Dockerfile**, and
   leave the Dockerfile path as `Dockerfile`.
6. **General**: Application name `calltrees`, Name `calltrees-backend`.
7. **Deploy**: check **Create a route to the Application**, and make sure
   **Target port** is `8000`.
8. Click **Create**.

You land on the **Topology** page with a circle for `calltrees-backend`. It
will take a couple of minutes to build. The little icons around the circle show
the build running.

**Expect it to fail to start at first.** The pod will restart in a loop with a
red ring, because it cannot find `providers.json` — you have created it, but
have not attached it yet. That is the next step. (Click the circle → **Resources**
→ under Pods click **View logs** to see it say so, which is worth doing once so
you recognise the sight.)

## Step 4 — Attach the config to the backend

1. Switch the top-left dropdown to **Administrator**.
2. Left menu → **Workloads** → **Deployments** → click **calltrees-backend**.
3. Top right, **Actions** → **Edit Deployment**, then switch to the **YAML**
   tab (some versions of the web UI call it "Edit Deployment (YAML)").
4. You are looking at the whole definition of the deployment. Find the line
   `containers:` and, a few lines below it, the container's `name:` and
   `image:`. You are adding two blocks.

   **First**, inside the container (line up `volumeMounts` exactly under
   `image:`):

   ```yaml
         - name: calltrees-backend
           image: ...
           volumeMounts:
             - name: config
               mountPath: /app/config
               readOnly: true
   ```

   **Second**, at the end of the same `spec:` that holds `containers:` — line
   `volumes:` up exactly under `containers:`:

   ```yaml
         containers:
           - name: calltrees-backend
             ...
         volumes:
           - name: config
             configMap:
               name: calltrees-config
   ```

5. Click **Save**.

This is the only step in the whole walkthrough that asks you to edit text
rather than fill in a field, and it is worth knowing why: a ConfigMap can be
handed to a program either as environment variables or as *files*, and this one
has to be a file, because the backend reads `providers.json` off disk. The
Environment tab you will meet in step 6 only does the first kind.

Some versions of the web UI offer **Actions** → **Add storage** on the same
page, with a ConfigMap option. If yours does, use it instead — mount
`calltrees-config` at `/app/config` and you can skip the YAML entirely.

Two things about YAML, since you are in it: indentation is the whole language
(a space too few or too many changes what belongs to what), and **spaces
only** — a tab will be rejected. If it refuses to save, that is almost always
what happened; press cancel, reopen, and try again rather than fighting it.

The pod restarts on its own. Within a few seconds the red ring goes away.

## Step 5 — Build and run the calltrees UI

Same as step 3, with three different answers:

1. **Developer** perspective → **+Add** → **Import from Git**.
2. Same Git Repo URL.
3. **Show advanced Git options** → **Context dir**: `/frontend`
4. **General**: Application name `calltrees`, Name `calltrees-frontend`.
5. **Deploy**: check **Create a route**, **Target port** `8080`.
6. Click **Create**.

## Step 6 — Tell the calltrees UI where the backend is

The calltrees UI is a web page running in *your* browser, so it needs a public
address for the API, not an internal one. It reads that address when its
container starts, which is why you set it here rather than at build time.

1. Left menu → **Networking** → **Routes** (Developer perspective: **Routes**).
2. Find the row for **calltrees-backend** and copy its **Location** — something
   like `https://calltrees-backend-calltrees.apps.your-cluster.example.com`.
3. Go to **Topology**, click the **calltrees-frontend** circle.
4. In the panel, **Actions** → **Edit Deployment**, and find the
   **Environment** section (in the Administrator view it is a tab called
   **Environment** on the Deployment page — either works).
5. Add one variable:

   | Name | Value |
   |---|---|
   | `CALLTREES_API_BASE` | the URL you copied, with `/api` on the end |

   So: `https://calltrees-backend-calltrees.apps.your-cluster.example.com/api`

6. **Save**. The UI pod restarts by itself.

## Step 7 — Open it

**Topology** → click the **calltrees-frontend** circle → click the little arrow
icon on the top-right of the circle (or copy its Route Location). The app opens.
Pick a provider, set a time range, press **Build trees**.

## If something is wrong

**How to look at anything:** Topology → click the circle → **Resources** →
under **Pods**, click the pod name → **Logs**. Almost every question is
answered there.

| What you see | What it usually means |
|---|---|
| Backend pod restarting, red ring | It cannot read `providers.json`. Step 4 was missed, or the ConfigMap key is not named exactly `providers.json`. |
| `CrashLoopBackOff` | The pod starts and dies immediately. Read the logs; this app says why in its first lines. |
| calltrees UI loads, but says "Cannot reach the API" | `CALLTREES_API_BASE` is missing, has a typo, or is missing the `/api` on the end. Open that URL in a browser tab — you should see JSON. |
| calltrees UI loads, API URL is right, still failing | Open the backend's Route once in a browser and accept the certificate if the cluster uses a self-signed one; the browser silently refuses those from a page. |
| Build fails immediately | The **Context dir** is wrong. It must be `/backend` or `/frontend`. |
| A build says it cannot clone | The cluster cannot reach your Git URL. Nothing to do with this app. |

## Making a change later

Push to Git, then: Topology → click the circle → **Actions** → **Start Build**.
The new version replaces the old one when it is ready. You do not repeat any of
the setup.

---

The rest of this page is the same deployment done from the command line, plus
the reasoning behind how the images are built. You do not need it to get
running.

# From the command line

## 1. Build and push the two images

```bash
oc new-project calltrees                     # or use an existing one

# From the repository root. Each image has its own build context: the backend
# never sees frontend/, and the UI never sees your config or mocks.
docker build -t <registry>/calltrees-backend:1.0.0  ./backend
docker build -t <registry>/calltrees-frontend:1.0.0 ./frontend
docker push <registry>/calltrees-backend:1.0.0
docker push <registry>/calltrees-frontend:1.0.0
```

Building in the cluster instead:

```bash
oc new-build --binary --strategy=docker --name=calltrees-backend
oc start-build calltrees-backend --from-dir=backend --follow
oc new-build --binary --strategy=docker --name=calltrees-frontend
oc start-build calltrees-frontend --from-dir=frontend --follow
```

## 2. The config, as a ConfigMap

`config/` is deliberately not in the image: it names real hosts, and the
optional service configs carry tokens. Create it from your own files —

```bash
oc create configmap calltrees-config \
  --from-file=providers.json=backend/config/providers.json \
  --from-file=scoring.json=backend/config/scoring.json        # optional
  # ...and identity.json / transcripts.json / llm.json if you use them
```

— or, when a token is in one of them, use a Secret and mount it at the same
path. Only `providers.json` is required; a missing optional file means that
feature is simply off.

`${ENV_VAR}` inside any of those files is substituted at start-up, so the token
itself can stay in a Secret and be handed to the pod as an environment
variable:

```bash
oc create secret generic calltrees-tokens --from-literal=ACME_TOKEN=...
oc set env deploy/calltrees-backend --from=secret/calltrees-tokens
```

## 3. Apply

```bash
oc apply -f deploy/openshift/backend.yaml
oc apply -f deploy/openshift/frontend.yaml

oc set image deploy/calltrees-backend  backend=<registry>/calltrees-backend:1.0.0
oc set image deploy/calltrees-frontend frontend=<registry>/calltrees-frontend:1.0.0
```

## 4. Tell the UI where the API is

The UI image is built once and rolled into whichever namespace wants it, so the
API's address is a **run-time** setting, written into the page when the
container starts:

```bash
oc set env deploy/calltrees-frontend \
  CALLTREES_API_BASE=https://$(oc get route calltrees-backend -o jsonpath='{.spec.host}')/api
```

Because that is a different origin from the UI's, the backend has to allow it.
The manifest ships `CALLTREES_CORS_ORIGINS: "*"`, which is fine on a closed
network; to be strict:

```bash
oc set env deploy/calltrees-backend \
  CALLTREES_CORS_ORIGINS=https://$(oc get route calltrees -o jsonpath='{.spec.host}')
```

`deploy.sh` does steps 3 and 4 in one go.

## What the images assume, and why

Both run under OpenShift's default `restricted-v2` SCC with no changes:

- **an arbitrary UID in group 0.** Neither image depends on a named user or a
  home directory; everything they read is readable by the root *group*.
- **no privileged ports.** The API listens on 8000 and the UI on 8080.
- **`CALLTREES_HOST=0.0.0.0`.** A listening address is an interface of the pod,
  never the Service or Route name in front of it — and `127.0.0.1`, the default
  for a laptop, is one nothing outside the pod can reach. `main.py` refuses to
  start on a name that does not resolve and warns when it finds itself on
  loopback inside a cluster.
- **the backend writes nothing**, so its manifest asks for a read-only root
  filesystem. The UI's nginx does write — its rendered server block, `config.js`
  and its caches — so those three paths are `emptyDir`s.

## Things that bite

**A `file` provider needs its data.** A registry entry of type `file` with a
relative path resolves against the backend's working directory (`/app`), which
holds only `src/`. Mount the export and use an absolute path.

**Long builds.** A build against a paced provider can run for minutes and the
progress stream stays open for the whole of it, so the backend's Route carries
`haproxy.router.openshift.io/timeout: 600s`. Raise it if your provider is
slower than that.

**Jobs live in memory.** Two replicas of the backend means a client polling
`/api/builds/{id}` can hit the pod that never ran it. Keep it at one replica, or
put a session cookie / sticky Route in front of it, until jobs move to shared
storage.

## The other topology: one Route

If you would rather the browser only ever spoke to one host, leave
`CALLTREES_API_BASE` empty and point nginx at the backend Service instead:

```bash
oc set env deploy/calltrees-frontend \
  CALLTREES_API_BASE- BACKEND_URL=http://calltrees-backend:8000
oc delete route calltrees-backend        # optional; keeps /docs reachable
```

The UI then serves `/api` from its own origin and CORS never enters the
picture. Set `BACKEND_URL` only when that Service exists: nginx refuses to
start if it is told about an upstream it cannot resolve.
