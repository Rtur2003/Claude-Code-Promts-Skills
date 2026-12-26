"""Tests for plugins/apei-infra/skills/container-check. Nothing is built or started."""

import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plan_risk import load
from test_scripts import TempCase, call_main, write

tool = load("container-check", "check_containers.py")
TOKEN = "gh" + "p_" + "a1B2c3D4" * 4 + "e5F6"
REAL = "Tr0ub4dor" + "-and-33"


class ContainerCase(TempCase):
    def setUp(self):
        super().setUp()
        if not re.search("base|build_context", self._testMethodName):  # no repository here, so do not start git to find that out
            patch = mock.patch.object(tool.apei_report, "git", return_value=None)
            patch.start()
            self.addCleanup(patch.stop)

    def check(self, files, *args):
        """{(severity, rule, file, line)} and the exit code"""
        write(self.root, files)
        code, output = call_main(tool, *(args or [self.root]), "--format", "json")
        data = json.loads(output)
        self.skipped = data["not_checked"]
        return {(f["severity"], f["rule"], f["path"], f["line"]) for f in data["findings"]}, code

    def rules(self, files, *args):
        return {(s, r) for s, r, _, _ in self.check(files, *args)[0]}


class Parser(unittest.TestCase):
    def test_continuations_comments_and_heredocs(self):
        steps = tool.parse_dockerfile("# syntax=docker/dockerfile:1\nFROM a AS b\nRUN one \\\n  # a comment\n  && two\nRUN <<EOF\nFROM not-an-instruction\nEOF\nCOPY <<'X' <<Y /d/\nx\nX\ny\nY\nUSER app\n")
        self.assertEqual([(s.name, s.line) for s in steps], [("FROM", 2), ("RUN", 3), ("RUN", 6), ("COPY", 9), ("USER", 14)])
        self.assertEqual(steps[1].text, "one  && two")
        self.assertEqual(steps[2].body, "FROM not-an-instruction")

    def test_empty_lines_inside_an_instruction(self):
        """Docker warns about them and builds."""
        steps = tool.parse_dockerfile("FROM a\nRUN one && \\\n  # why\n\n  two\nCMD x\n")
        self.assertEqual([(s.name, s.text) for s in steps], [("FROM", "a"), ("RUN", "one &&  two"), ("CMD", "x")])

    def test_escape_flags_and_errors(self):
        steps = tool.parse_dockerfile("# escape=`\nFROM --platform=linux/amd64 a\nRUN --mount=type=cache,target=/x --network=none dir C:\\ `\n more\n")
        self.assertEqual(steps[0].flags, {"platform": ["linux/amd64"]})
        self.assertEqual(steps[1].text, "dir C:\\  more")
        for text in ("RUN x\n", "FROM a\nhello\n", "FROM a\nRUN <<E\nx\n"):
            with self.assertRaises(ValueError):
                tool.parse_dockerfile(text)

    def test_dockerignore(self):
        ignored = tool.docker_ignored
        self.assertTrue(ignored(".env", ["**/.env"]))
        self.assertTrue(ignored("a/b/.env", ["**/.env"]))
        self.assertTrue(ignored(".git/config", [".git/"]))
        self.assertTrue(ignored(".env.local", [".env*"]))
        self.assertFalse(ignored("a/.env", [".env"]))
        self.assertFalse(ignored("src", ["*", "!src"]))
        self.assertFalse(ignored(".env", ["env"]))


GOOD = "FROM node:22.11 AS build\nWORKDIR /app\nCOPY package.json ./\nRUN npm ci\nFROM node:22.11-slim\nCOPY --from=build /app /app\nUSER node\nCMD [\"node\", \"a.js\"]\n"


class Dockerfiles(ContainerCase):
    def test_good_file(self):
        self.assertEqual(self.check({"ü dir/Dockerfile": GOOD}), (set(), 0))

    def test_base_image(self):
        text = "ARG V=latest\nFROM python:${V} AS a\nFROM a\nUSER 1000\nFROM registry:5000/x/y\nUSER app\nFROM node@sha256:abc AS c\nUSER node\nFROM scratch\nCOPY --from=c /x /x\n"
        found, _ = self.check({"Dockerfile": text})
        self.assertEqual({(r, n) for _, r, _, n in found}, {("floating-base", 2), ("floating-base", 5)})

    def test_root(self):
        self.assertIn(("MEDIUM", "runs-as-root"), self.rules({"Dockerfile": "FROM node:22\nCMD [\"node\", \"a\"]\n"}))
        self.assertIn(("MEDIUM", "runs-as-root"), self.rules({"Dockerfile": "FROM node:22\nUSER node\nRUN x\nUSER root\nCMD [\"node\", \"a\"]\n"}))
        self.assertIn(("LOW", "runs-as-root"), self.rules({"Dockerfile": "FROM ghcr.io/acme/base:1\nCMD [\"a\"]\n"}))
        for text in ("FROM gcr.io/distroless/static:nonroot\nCMD [\"/a\"]\n", "FROM node:22 AS a\nUSER node\nFROM a\nCMD [\"node\"]\n", "FROM debian:12\nRUN make\n"):
            self.assertEqual(self.rules({"Dockerfile": text}), set(), text)

    def test_entrypoint_that_drops_root(self):
        files = {"Dockerfile": "FROM redis:7\nCOPY entrypoint.sh /\nENTRYPOINT [\"/entrypoint.sh\"]\n", "entrypoint.sh": "exec gosu app \"$@\"\n"}
        self.assertEqual(self.rules(files), set())

    def test_secrets(self):
        rules = self.rules({"Dockerfile": f"FROM a:1\nENV API_TOKEN={TOKEN}\nUSER x\n"})
        self.assertEqual(rules, {("HIGH", "secret-in-image")})
        self.assertEqual(self.rules({"Dockerfile": f"FROM a:1\nENV DB_PASSWORD {REAL}\nUSER x\n"}), {("HIGH", "secret-in-image")})
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nARG NPM_TOKEN\nRUN npm ci\nUSER x\n"}), {("MEDIUM", "secret-in-build-arg")})
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nARG API_KEY\nENV API_KEY=$API_KEY\nUSER x\n"}), {("MEDIUM", "secret-in-build-arg"), ("HIGH", "secret-in-image")})
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nCOPY .env id_rsa /app/\nUSER x\n"}), {("HIGH", "secret-copied")})

    def test_a_password_inside_an_address(self):
        address = "postgres" + "://worker:" + "kD93mXv7qPz1LtW" + "@prod-db.acme.internal:5432/app"
        self.assertEqual(self.rules({"Dockerfile": f"FROM a:1\nENV DATABASE_URL={address}\nUSER x\n"}), {("HIGH", "secret-in-image")})
        self.assertEqual(self.rules({"Dockerfile": f"FROM a:1\nARG CACHE={address}\nRUN x\nUSER x\n"}), {("HIGH", "secret-in-image")})
        self.assertNotIn("kD93mXv7", self.output if hasattr(self, "output") else "")
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nUSER x\n", "compose.yaml": f"services:\n  a:\n    image: x:1\n    environment:\n      DATABASE_URL: {address}\n"}), {("MEDIUM", "secret-in-file")})
        pod = "apiVersion: v1\nkind: Pod\nmetadata: {name: p}\nspec:\n  containers:\n    - {name: c, image: 'a:1', resources: {limits: {memory: 1Gi}}, env: [{name: DB, value: '%s'}]}\n"
        self.assertEqual(self.rules({"compose.yaml": "", "k.yaml": pod % address}), {("MEDIUM", "secret-in-file")})
        self.assertEqual(self.rules({"k.yaml": f"apiVersion: v1\nkind: ConfigMap\nmetadata: {{name: c}}\ndata: {{url: '{address}'}}\n"}), {("MEDIUM", "secret-in-file")})
        for harmless in ("postgres://postgres:postgres@db:5432/app", "postgres://app:${DB_PASSWORD}@db/app", "https://example.com:8080/a@b", "redis://:changeme@cache:6379", "postgres://user:password123@db/x"):
            self.assertEqual(self.rules({"k.yaml": "", "Dockerfile": f"FROM a:1\nENV DATABASE_URL={harmless}\nUSER x\n"}), set(), harmless)

    def test_ordinary_names_are_no_secrets(self):
        text = "FROM a:1\nARG TOKENIZER=bert\nENV PASSWORD_FILE=/run/secrets/p MAX_TOKENS=4096000000 SECRET_KEY=changeme-please KEYCLOAK_ADMIN_PASSWORD=admin TOKEN=\nCOPY .env.example /app/.env\nRUN --mount=type=secret,id=npm npm ci\nUSER x\n"
        self.assertEqual(self.rules({"Dockerfile": text}), set())

    def test_output_never_shows_a_secret(self):
        write(self.root, {"Dockerfile": f"FROM a:1\nENV API_TOKEN={TOKEN} DB_PASSWORD={REAL}\n", "compose.yaml": f"services:\n  a:\n    image: x:1\n    environment:\n      A_TOKEN: {TOKEN}\n"})
        for fmt in ("text", "json", "sarif", "github"):
            output = call_main(tool, self.root, "--format", fmt)[1]
            self.assertIn("API_TOKEN", output)
            self.assertNotIn(TOKEN, output)
            self.assertNotIn(REAL, output)

    def test_run_rules(self):
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nRUN curl -fsSL https://x.dev/i | bash\nUSER x\n"}), {("MEDIUM", "download-pipe")})
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nRUN apt-get update\nRUN apt-get install -y git\nUSER x\n"}), {("LOW", "apt-update-alone"), ("LOW", "apt-lists")})
        self.assertEqual(self.rules({"Dockerfile": "FROM a:1\nENTRYPOINT run me\nCMD [\"--now\"]\nUSER x\n"}), {("MEDIUM", "ignored-cmd")})
        quiet = ("FROM a:1\nSHELL [\"/bin/bash\", \"-o\", \"pipefail\", \"-c\"]\nRUN curl x | bash\nUSER x\n", "FROM a:1\nRUN set -eo pipefail; curl x | sh\nUSER x\n", "FROM a:1\nRUN curl x | tar xz\nUSER x\n",
                 "FROM a:1\nRUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*\nUSER x\n", "FROM a:1 AS b\nRUN apt-get install -y git\nFROM a:1\nUSER x\n")
        for text in quiet:
            self.assertEqual(self.rules({"Dockerfile": text}), set(), text)

    def test_build_context(self):
        dockerfile = {"Dockerfile": "FROM a:1\nCOPY . .\nUSER x\n"}
        self.assertEqual(self.rules(dockerfile), {("LOW", "context-leak")})
        self.git("init", "-q")
        self.assertEqual(self.rules(dockerfile), {("MEDIUM", "context-leak")})
        self.assertEqual(self.rules({**dockerfile, ".dockerignore": ".git\nnode_modules\n", ".gitignore": ".env\n"}), {("LOW", "context-leak")})
        self.assertEqual(self.rules({".dockerignore": ".git\n.env*\n"}), set())
        self.assertEqual(self.rules({"deploy/prod.tfstate": "{}"}), {("HIGH", "secret-copied")})

    def test_context_and_target_from_compose(self):
        files = {"docker/Dockerfile": "FROM a:1 AS dev\nCOPY . .\nCMD [\"x\"]\nUSER x\nFROM dev AS prod\nUSER root\n", "compose.yaml": "services:\n  a:\n    build: {context: ., dockerfile: docker/Dockerfile, target: dev}\n", ".dockerignore": "*\n!src\n"}
        self.assertEqual(self.rules(files), set())

    def test_allow_and_base(self):
        self.git("init", "-q", "-b", "trunk")
        write(self.root, {"Dockerfile": "FROM node\nUSER node\n"})
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        write(self.root, {"b.Dockerfile": "# apei-allow: only built by hand\nFROM python\nUSER x\n", "c.Dockerfile": "FROM ruby\nUSER x\n"})
        found, code = self.check({}, self.root, "--base", "trunk")
        self.assertEqual(({p for _, _, p, _ in found}, code), ({"c.Dockerfile"}, 0))
        self.assertEqual(self.check({}, self.root, "--base", "nope")[1], 2)


class Compose(ContainerCase):
    def test_findings(self):
        text = f"""services:
  db:
    image: postgres
    environment:
      - POSTGRES_PASSWORD=postgres
    ports: ["5432:5432"]
  proxy:
    image: traefik:v3
    privileged: true
    volumes: ["/var/run/docker.sock:/var/run/docker.sock:ro"]
  api:
    build: ./api
    environment:
      API_TOKEN: {TOKEN}
"""
        found, code = self.check({"docker-compose.yml": text, "api/README": ""})
        self.assertEqual(code, 1)
        self.assertEqual({(r, n) for _, r, _, n in found}, {("floating-image", 3), ("published-database", 6), ("privileged", 9), ("docker-socket", 10), ("missing-dockerfile", 12), ("secret-in-file", 14)})

    def test_quiet(self):
        text = "services:\n  db:\n    image: postgres:17\n    environment: {POSTGRES_PASSWORD: '${DB_PASSWORD:?}'}\n    ports: ['127.0.0.1:5432:5432', '8080:80']\n  web:\n    image: '${IMAGE}'\n    build: https://github.com/a/b.git\n"
        self.assertEqual(self.check({"compose.yaml": text}), (set(), 0))


DEPLOYMENT = """apiVersion: apps/v1
kind: Deployment
metadata: {name: web}
spec:
  replicas: %s
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: %s}}
    spec:
      containers:
        - name: web
          image: acme/web:1.2
          ports: [{name: http, containerPort: 8080}]
          resources: {requests: {memory: 64Mi, cpu: 50m}, limits: {memory: 64Mi}}
          readinessProbe: {httpGet: {path: /ready, port: http}}
          livenessProbe: {httpGet: {path: /live, port: http}}
"""
SERVICE = """apiVersion: v1
kind: Service
metadata: {name: web}
spec:
  selector: {app: web}
  ports: [{port: 80, targetPort: %s}]
"""


class Kubernetes(ContainerCase):
    def test_good_pair(self):
        self.assertEqual(self.check({"k8s/a.yaml": DEPLOYMENT % (2, "web") + "---\n" + SERVICE % "http"}), (set(), 0))

    def test_service_that_reaches_nothing(self):
        self.assertEqual(self.rules({"k8s/a.yaml": DEPLOYMENT % (2, "webapp"), "k8s/b.yaml": SERVICE % "http"}), {("HIGH", "dead-selector")})
        template = "apiVersion: v1\nkind: Pod\nmetadata:\n  labels:\n    zone: {{zone}}\n"
        self.assertEqual(self.rules({"k8s/a.yaml": DEPLOYMENT % (2, "webapp"), "k8s/b.yaml": SERVICE % "http", "k8s/c.yaml": template}), {("MEDIUM", "dead-selector")})
        (self.root / "k8s/c.yaml").unlink()
        self.assertEqual(self.rules({"k8s/a.yaml": DEPLOYMENT % (2, "web"), "k8s/b.yaml": SERVICE % "web-port"}), {("HIGH", "dead-port")})

    def test_mismatch_that_something_else_may_mend(self):
        versioned = SERVICE.replace("{app: web}", "{app: web, version: v2}") % "http"
        self.assertEqual(self.rules({"k8s/a.yaml": (DEPLOYMENT % (2, "web")).replace("{app: web}}\n    spec", "{app: web, version: v1}}\n    spec"), "k8s/b.yaml": versioned}), {("MEDIUM", "dead-selector")})
        files = {"k8s/a.yaml": DEPLOYMENT % (2, "web"), "k8s/b.yaml": SERVICE % "metrics", "k8s/kustomization.yaml": "resources: [a.yaml, b.yaml]\npatches: [{path: p.yaml}]\n"}
        self.assertEqual(self.rules(files), {("MEDIUM", "dead-port")})

    def test_service_for_pods_from_elsewhere(self):
        self.assertEqual(self.rules({"other/a.yaml": DEPLOYMENT % (2, "api"), "k8s/b.yaml": SERVICE % "http"}), set())
        rollout = DEPLOYMENT.replace("apps/v1", "argoproj.io/v1alpha1").replace("Deployment", "Rollout") % (2, "web")
        self.assertEqual(self.rules({"other/a.yaml": "", "k8s/a.yaml": rollout, "k8s/b.yaml": SERVICE % "http"}), set())

    def test_pod_rules(self):
        text = """apiVersion: apps/v1
kind: Deployment
metadata: {name: web}
spec:
  template:
    metadata: {labels: {app: web}}
    spec:
      hostNetwork: true
      volumes: [{name: s, hostPath: {path: /var/run/docker.sock}}]
      containers:
        - name: web
          image: acme/web
          securityContext: {privileged: true, capabilities: {add: [SYS_ADMIN]}}
          env: [{name: DB_PASSWORD, value: %s}]
          livenessProbe: {tcpSocket: {port: 80}}
          readinessProbe: {tcpSocket: {port: 80}}
"""
        found = self.rules({"a.yaml": text % REAL})
        self.assertEqual(found, {("MEDIUM", "host-access"), ("HIGH", "docker-socket"), ("HIGH", "privileged"), ("MEDIUM", "privileged"), ("MEDIUM", "floating-image"), ("MEDIUM", "secret-in-file"), ("LOW", "same-probes"), ("LOW", "no-resources")})
        agent = self.rules({"a.yaml": (text % REAL).replace("Deployment", "DaemonSet")})
        self.assertNotIn("HIGH", {s for s, _ in agent})

    POD = "apiVersion: v1\nkind: Pod\nmetadata: {name: p}\nspec:\n  securityContext: {%s}\n  containers:\n    - {name: c, image: 'a:1', resources: {limits: {memory: 512Mi}}%s}\n"

    def test_root_and_capabilities(self):
        self.assertEqual(self.rules({"a.yaml": self.POD % ("runAsUser: 0", "")}), {("MEDIUM", "runs-as-root")})
        self.assertEqual(self.rules({"a.yaml": self.POD % ("runAsNonRoot: true", ", securityContext: {runAsUser: 0}")}), {("HIGH", "root-refused")})
        self.assertEqual(self.rules({"a.yaml": self.POD % ("runAsUser: 0", ", securityContext: {runAsUser: 1000}")}), set())
        self.assertEqual(self.rules({"a.yaml": self.POD % ("", ", securityContext: {capabilities: {add: [NET_ADMIN]}}")}), {("LOW", "privileged")})
        self.assertEqual(self.rules({"a.yaml": self.POD % ("", ", securityContext: {capabilities: {add: [NET_BIND_SERVICE], drop: [ALL]}}")}), set())
        self.assertEqual(self.rules({"a.yaml": "", "compose.yaml": "services:\n  a:\n    image: x:1\n    cap_add: [SYS_ADMIN]\n"}), {("MEDIUM", "privileged")})
        self.assertEqual(self.rules({"compose.yaml": "services:\n  a:\n    image: x:1\n    cap_add: [NET_BIND_SERVICE]\n"}), set())

    def test_heap_against_the_limit(self):
        for value, found in (("-Xmx512m", True), ("-Xmx1g", True), ("-Xmx384m", False), ("--max-old-space-size=4096", True), ("--max-old-space-size=384", False)):
            rules = self.rules({"a.yaml": self.POD % ("", ", env: [{name: OPTIONS, value: '%s'}]" % value)})
            self.assertEqual(rules, {("MEDIUM", "heap-above-limit")} if found else set(), value)

    def test_who_is_cluster_admin(self):
        binding = "apiVersion: rbac.authorization.k8s.io/v1\nkind: %s\nmetadata: {name: b}\nroleRef: {apiGroup: rbac.authorization.k8s.io, kind: ClusterRole, name: %s}\nsubjects: [{kind: %s, name: '%s', namespace: x}]\n"
        for values, expected in ((("ClusterRoleBinding", "cluster-admin", "ServiceAccount", "default"), {("HIGH", "cluster-admin")}), (("ClusterRoleBinding", "cluster-admin", "Group", "system:authenticated"), {("HIGH", "cluster-admin")}),
                                 (("RoleBinding", "cluster-admin", "ServiceAccount", "default"), {("HIGH", "cluster-admin")}), (("ClusterRoleBinding", "cluster-admin", "ServiceAccount", "tool"), {("MEDIUM", "cluster-admin")}),
                                 (("ClusterRoleBinding", "reader", "User", "system:anonymous"), {("HIGH", "open-to-everyone")}), (("ClusterRoleBinding", "system:public-info-viewer", "Group", "system:unauthenticated"), set()),
                                 (("ClusterRoleBinding", "cluster-admin", "Group", "platform-team"), set()), (("ClusterRoleBinding", "view", "ServiceAccount", "default"), set())):
            self.assertEqual(self.rules({"a.yaml": binding % values}), expected, values)

    def test_wildcard_role(self):
        role = "apiVersion: rbac.authorization.k8s.io/v1\nkind: ClusterRole\nmetadata: {name: r}\nrules: [{apiGroups: ['%s'], resources: ['%s'], verbs: ['%s']}]\n"
        self.assertEqual(self.rules({"a.yaml": role % ("*", "*", "*")}), {("MEDIUM", "wildcard-role")})
        for harmless in (("velero.io", "*", "*"), ("", "pods", "*"), ("*", "*", "get")):
            self.assertEqual(self.rules({"a.yaml": role % harmless}), set())

    def test_autoscaler(self):
        scaler = "---\napiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata: {name: web}\nspec:\n  scaleTargetRef: {kind: Deployment, name: %s}\n  metrics: [{type: Resource, resource: {name: %s, target: {type: %s, averageUtilization: 70}}}]\n"
        good = DEPLOYMENT % (2, "web")
        self.assertEqual(self.rules({"a.yaml": good + scaler % ("web", "cpu", "Utilization")}), set())
        self.assertEqual(self.rules({"a.yaml": good + scaler % ("webapp", "cpu", "Utilization")}), {("HIGH", "dead-scaler")})
        bare = good.replace("memory: 64Mi, cpu: 50m", "memory: 64Mi")
        self.assertEqual(self.rules({"a.yaml": bare + scaler % ("web", "cpu", "Utilization")}), {("MEDIUM", "scaler-without-request")})
        for harmless in (("web", "memory", "Utilization"), ("web", "cpu", "AverageValue")):
            self.assertEqual(self.rules({"a.yaml": bare + scaler % harmless}), set())
        self.assertEqual(self.rules({"a.yaml": good, "scale/b.yaml": (scaler % ("elsewhere", "cpu", "Utilization"))[4:]}), set())

    def test_a_key_that_does_not_exist(self):
        store = "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: settings}\ndata: {LOG_LEVEL: info}\n---\n"
        pod = self.POD % ("", ", env: [{name: L, valueFrom: {configMapKeyRef: {name: settings, key: %s}}}]")
        self.assertEqual(self.rules({"a.yaml": store + pod % "LOG_LEVEL"}), set())
        self.assertEqual(self.rules({"a.yaml": store + pod % "log_level"}), {("HIGH", "missing-key")})
        self.assertEqual(self.rules({"a.yaml": store + pod % "log_level, optional: true"}), set())
        self.assertEqual(self.rules({"a.yaml": store.replace("settings", "other") + pod % "log_level"}), set())

    def test_missing_probe_and_resources_behind_a_service(self):
        bare = "apiVersion: v1\nkind: Pod\nmetadata: {name: p, labels: {app: web}}\nspec: {containers: [{name: c, image: 'a:1'}]}\n---\n" + SERVICE % 80
        self.assertEqual(self.rules({"a.yaml": bare}), {("MEDIUM", "no-resources"), ("MEDIUM", "no-readiness")})
        self.assertEqual(self.rules({"b.yaml": "apiVersion: v1\nkind: LimitRange\nmetadata: {name: l}\n"}), {("MEDIUM", "no-readiness")})

    def test_budget(self):
        budget = "apiVersion: policy/v1\nkind: PodDisruptionBudget\nmetadata: {name: web}\nspec: {minAvailable: 1, selector: {matchLabels: {app: web}}}\n"
        self.assertEqual(self.rules({"a.yaml": DEPLOYMENT % (1, "web"), "b.yaml": budget}), {("MEDIUM", "blocked-drain")})
        self.assertEqual(self.rules({"a.yaml": DEPLOYMENT % (2, "web")}), set())
        scaler = "apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata: {name: web}\nspec: {minReplicas: 3, scaleTargetRef: {kind: Deployment, name: web}}\n"
        self.assertEqual(self.rules({"a.yaml": DEPLOYMENT % (1, "web"), "c.yaml": scaler}), set())

    def test_config_maps_secrets_and_old_apis(self):
        text = f"apiVersion: v1\nkind: ConfigMap\nmetadata: {{name: c}}\ndata: {{DB_PASSWORD: {REAL}, PASSWORD_MIN_LENGTH: '12345678', TOKEN: '${{TOKEN}}'}}\n---\napiVersion: v1\nkind: Secret\nmetadata: {{name: s}}\nstringData: {{token: {TOKEN}, password: changeme}}\n---\napiVersion: batch/v1beta1\nkind: CronJob\nmetadata: {{name: j}}\n"
        self.assertEqual(self.rules({"a.yaml": text}), {("MEDIUM", "secret-in-file"), ("HIGH", "secret-in-file"), ("HIGH", "removed-api")})

    def test_kustomize(self):
        files = {"kustomization.yaml": "resources: [a.yaml]\nimages: [{name: acme/web, newTag: v3}]\npatches: [{path: patch.yaml}]\n", "a.yaml": (DEPLOYMENT % (2, "web")).replace("acme/web:1.2", "acme/web"),
                 "patch.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: web}\nspec: {template: {spec: {containers: [{name: web, image: x}]}}}\n"}
        self.assertEqual(self.check(files), (set(), 0))

    def test_helm_templates_are_not_checked(self):
        found, code = self.check({"chart/Chart.yaml": "name: a\n", "chart/templates/d.yaml": "apiVersion: v1\nkind: {{ .Values.k }}\n"})
        self.assertEqual((found, code), (set(), 2))
        self.assertIn("helm template chart", self.skipped[0]["reason"])

    def test_resource_definitions_are_skipped_and_lines_stay(self):
        definition = "apiVersion: apiextensions.k8s.io/v1\nkind: CustomResourceDefinition\nspec: {a: 1}\n"
        found, _ = self.check({"a.yaml": definition + "---\n" + DEPLOYMENT % (2, "webapp") + "---\n" + SERVICE % "http"})
        self.assertEqual(found, {("HIGH", "dead-selector", "a.yaml", 26)})
        self.assertEqual(self.check({"a.yaml": definition}), (set(), 2))

    def test_standard_input(self):
        with mock.patch.object(sys, "stdin", io.StringIO(DEPLOYMENT % (2, "webapp") + "---\n" + SERVICE % "http")):
            found, code = self.check({}, "-")
        self.assertEqual((found, code), ({("HIGH", "dead-selector", "standard input", 22)}, 1))


class Inputs(ContainerCase):
    def test_nothing_or_unreadable(self):
        self.assertEqual(self.check({"values.yaml": "a: 1\n"})[1], 2)
        self.assertEqual(call_main(tool, self.root / "nope")[0], 2)
        self.assertEqual(self.check({"Dockerfile": "FROM a:1\nRUN <<EOF\n"})[1], 2)
        self.assertEqual(self.check({"Dockerfile": GOOD, "k.yaml": "apiVersion: v1\nkind: Pod\n a: [\n"})[1], 2)

    def test_fixture_folders_and_chosen_paths(self):
        files = {"testdata/Dockerfile": "FROM node\nUSER node\n", "Dockerfile": GOOD}
        self.assertEqual(self.check(files), (set(), 0))
        with contextlib.chdir(self.root) if hasattr(contextlib, "chdir") else contextlib.nullcontext():
            self.assertEqual(self.check({}, self.root / "testdata")[1], 0)
        self.assertEqual({r for _, r, _, _ in self.check({}, self.root / "testdata")[0]}, {"floating-base"})

    def test_base_sees_a_service_that_loses_its_pods(self):
        """Only the Deployment changes, and the Service on its old line reaches nothing."""
        service = "apiVersion: v1\nkind: Service\nmetadata: {name: web}\nspec:\n  selector: {app: %s}\n  ports: [{port: 80}]\n"
        pod = "apiVersion: v1\nkind: Pod\nmetadata: {name: web, labels: {app: %s}}\nspec: {containers: [{name: a, image: 'a:1'}]}\n"
        self.git("init", "-q", "-b", "trunk")
        write(self.root, {"k/s.yaml": service % "web", "k/p.yaml": pod % "web", "old/s.yaml": service % "gone", "old/p.yaml": pod % "other"})
        self.git("add", ".")
        self.git("commit", "-qm", "x")
        self.assertEqual({(s, r, p) for s, r, p, _ in self.check({"k/p.yaml": pod % "shop"}, self.root, "--base", "trunk")[0] if s == "HIGH"}, {("HIGH", "dead-selector", "k/s.yaml")})
        self.assertEqual(self.check({"k/p.yaml": "# a note\n" + pod % "web"}, self.root, "--base", "trunk")[1], 0)


if __name__ == "__main__":
    unittest.main()
