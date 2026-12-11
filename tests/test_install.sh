#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
TEST_DIR="$(mktemp -d)"
trap 'rm -f -- "$TEST_DIR/oc" "$TEST_DIR/helm" "$TEST_DIR/sleep" "$TEST_DIR/calls" "$TEST_DIR/output" "$TEST_DIR/manifest"; rmdir -- "$TEST_DIR"' EXIT

CHART="$ROOT_DIR/helm/kubeoptix-core-ai"
VALUES="$CHART/values.example.yaml"
for mode in default true false; do
  args=()
  if [[ "$mode" != default ]]; then
    args+=(--set "buildOnly=$mode")
  fi
  helm template kubeoptix-core-ai "$CHART" -f "$VALUES" "${args[@]}" >"$TEST_DIR/manifest"
  grep -q '^kind: BuildConfig$' "$TEST_DIR/manifest"
  grep -q '^kind: ImageStream$' "$TEST_DIR/manifest"
  grep -q 'meta.helm.sh/release-name: "kubeoptix-core-ai"' "$TEST_DIR/manifest"
  if [[ "$mode" == true ]]; then
    if grep -Eq '^kind: (StatefulSet|Service)$' "$TEST_DIR/manifest"; then
      echo 'Build-only chart rendered runtime resources' >&2
      exit 1
    fi
  else
    grep -q '^kind: StatefulSet$' "$TEST_DIR/manifest"
    grep -q '^kind: Service$' "$TEST_DIR/manifest"
    grep -q '^        - name: api$' "$TEST_DIR/manifest"
    if grep -q '^        - name: core-ai$' "$TEST_DIR/manifest"; then
      echo 'StatefulSet rendered an obsolete core-ai sidecar' >&2
      exit 1
    fi
  fi
done
echo 'PASS: build-only rendering excludes workloads; default and final rendering preserve them'

cat >"$TEST_DIR/oc" <<'EOF'
#!/usr/bin/env bash
printf 'oc %s\n' "$*" >>"$TEST_DIR/calls"
case "$*" in
  "apply "*) cat >/dev/null ;;
  "start-build "*)
    if [[ "${MODE:-}" == build-failure ]]; then exit 1; fi
    echo BUILD_COMPLETE >>"$TEST_DIR/calls"
    ;;
  "get buildconfig "*)
    if [[ "${MODE:-}" == prebuilt || "${MODE:-}" == missing-buildconfig ]]; then exit 1; fi
    if [[ "$*" == *spec.output.to.name* && "${MODE:-}" != missing-output ]]; then
      printf 'kubeoptix-core-ai:1.0.0'
    fi
    ;;
  "get istag "*)
    if [[ "${MODE:-}" == missing-image ]]; then exit 1; fi
    echo IMAGE_AVAILABLE >>"$TEST_DIR/calls"
    ;;
  "get pods "*) printf 'kubeoptix-core-ai-0' ;;
esac
EOF
cat >"$TEST_DIR/helm" <<'EOF'
#!/usr/bin/env bash
if [[ "$*" == "upgrade --help" ]]; then
  if [[ "${MODE:-}" != legacy-helm ]]; then
    printf '  --force-conflicts  Resolve server-side apply conflicts\n'
  fi
  exit 0
fi
printf 'helm %s\n' "$*" >>"$TEST_DIR/calls"
if [[ "$1" == upgrade ]]; then
  if [[ "${MODE:-}" == legacy-helm ]]; then
    if [[ " $* " == *" --force-conflicts "* ]]; then
      echo 'unknown flag: --force-conflicts' >&2
      exit 1
    fi
  elif [[ " $* " != *" --force-conflicts "* ]]; then
    echo 'conflict with "kubectl-client-side-apply": .spec.triggers' >&2
    exit 1
  fi
fi
if [[ "$1" == template && "${MODE:-}" != prebuilt ]]; then
  printf 'kind: BuildConfig\n'
fi
EOF
cat >"$TEST_DIR/sleep" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "$TEST_DIR/oc" "$TEST_DIR/helm" "$TEST_DIR/sleep"
export TEST_DIR
export PATH="$TEST_DIR:$PATH"

run_case() {
  export MODE="$1"
  local expected_status="$2"
  local status=0
  : >"$TEST_DIR/calls"
  bash "$ROOT_DIR/install.sh" -f "$VALUES" -x >"$TEST_DIR/output" 2>&1 || status=$?
  if [[ "$status" != "$expected_status" ]]; then
    cat "$TEST_DIR/output" >&2
    exit 1
  fi
  grep -q '^helm template .*--set buildOnly=true$' "$TEST_DIR/calls"
  if [[ "$expected_status" == 0 ]]; then
    grep -q '^helm upgrade .*--set buildOnly=false$' "$TEST_DIR/calls"
    if [[ "$MODE" != prebuilt ]]; then
      local build_line image_line deploy_line apply_line
      apply_line="$(grep -n '^oc apply ' "$TEST_DIR/calls" | cut -d: -f1)"
      build_line="$(grep -n '^BUILD_COMPLETE$' "$TEST_DIR/calls" | cut -d: -f1)"
      image_line="$(grep -n '^IMAGE_AVAILABLE$' "$TEST_DIR/calls" | cut -d: -f1)"
      deploy_line="$(grep -n '^helm upgrade ' "$TEST_DIR/calls" | cut -d: -f1)"
      (( apply_line < build_line && build_line < image_line && image_line < deploy_line ))
    elif grep -Eq '^oc (start-build|apply) ' "$TEST_DIR/calls"; then
      echo 'Prebuilt image flow attempted a build or applied an empty manifest' >&2
      exit 1
    fi
  elif grep -Eq '^helm upgrade |^oc rollout ' "$TEST_DIR/calls"; then
    echo 'Workload deployment continued without a successful build and image' >&2
    exit 1
  fi
}

run_case success 0
echo 'PASS: build resources, successful build and available image precede workload deployment'
echo 'PASS: Helm resolves field ownership conflicts from the build-resource apply phase'
run_case legacy-helm 0
echo 'PASS: Helm versions without --force-conflicts retain the existing command'
run_case build-failure 1
run_case missing-buildconfig 1
run_case missing-output 1
run_case missing-image 1
echo 'PASS: failed builds and missing images prevent workload deployment'
run_case prebuilt 0
echo 'PASS: prebuilt image flow skips build and empty manifests'
