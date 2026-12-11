#!/usr/bin/env bash
# Zero-Reboot WSL2 Native Runner for Google PLE ($400,000) 1st-Place Dev-Set Artifacts Generation
# Runs entirely inside WSL2 Linux filesystem (~/ple-workspace) so git core.symlinks=true & LF hold.
set -euo pipefail

WORK_ROOT="${HOME}/ple-workspace"
PLE_KIT="${WORK_ROOT}/ple"
ENTRY_DIR="${WORK_ROOT}/tll-ple-pareto-harness"

mkdir -p "${WORK_ROOT}"
git config --global core.autocrlf input
git config --global core.symlinks true

echo "[1/6] Ensuring Docker daemon, uv, and Harbor 0.20.0 are active inside WSL2..."
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update -qq
  sudo apt-get install -y -qq docker.io git curl python3-venv
fi
if ! sudo docker info >/dev/null 2>&1; then
  sudo dockerd >/tmp/wsl2-dockerd.log 2>&1 &
  sleep 4
fi
sudo usermod -aG docker "${USER}" || true
sudo chmod 666 /var/run/docker.sock || true

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="${HOME}/.local/bin:${PATH}"
fi
uv tool install harbor==0.20.0 --with websockets || true

echo "[2/6] Cloning/updating official google-research/ple & tll-ple-pareto-harness..."
if [ ! -d "${PLE_KIT}/.git" ]; then
  git clone https://github.com/google-research/ple.git "${PLE_KIT}"
else
  git -C "${PLE_KIT}" pull --ff-only
fi

if [ ! -d "${ENTRY_DIR}/.git" ]; then
  git clone https://github.com/aljjang95/tll-ple-pareto-harness.git "${ENTRY_DIR}"
fi

echo "[3/6] Copying upgraded v2.0 harness files into ${ENTRY_DIR}..."
SRC_BUNDLE="${1:-}"
if [ -n "${SRC_BUNDLE}" ] && [ -d "${SRC_BUNDLE}" ]; then
  cp -f "${SRC_BUNDLE}/submission.yaml" "${SRC_BUNDLE}/serve.py" "${SRC_BUNDLE}/harness.py" \
        "${SRC_BUNDLE}/taskbridge.py" "${SRC_BUNDLE}/requirements.txt" \
        "${SRC_BUNDLE}/.gitattributes" "${SRC_BUNDLE}/.gitignore" "${ENTRY_DIR}/"
  rm -rf "${ENTRY_DIR}/serve.mjs" "${ENTRY_DIR}/package.json" "${ENTRY_DIR}/src" "${ENTRY_DIR}/test"
  mkdir -p "${ENTRY_DIR}/tests"
  cp -rf "${SRC_BUNDLE}/tests/"* "${ENTRY_DIR}/tests/"
fi

echo "[4/6] Validating submission.yaml & running unit/E2E suite..."
python3 -W error "${ENTRY_DIR}/tests/test_ple_v2_suite.py"
(cd "${PLE_KIT}" && uv run python -m kit validate "${ENTRY_DIR}")

echo "[5/6] Checking local.env (MODEL_PROXY_URL / MODEL_PROXY_KEY / HF_TOKEN)..."
LOCAL_ENV="${PLE_KIT}/local.env"
if [ ! -f "${LOCAL_ENV}" ]; then
  cat > "${LOCAL_ENV}" <<'ENV_EOF'
MODEL_PROXY_URL=http://localhost:4000
MODEL_PROXY_KEY=ple-local-proxy-token
# Add HF_TOKEN=<your_huggingface_read_token_after_accepting_google/physical-engineerings-last-exam>
ENV_EOF
  echo "Created ${LOCAL_ENV}. Populate HF_TOKEN and ensure proxy on :4000 is running, then re-run."
  exit 0
fi

echo "[6/6] Running kit check, 29-task eval/run.py, offline artifact grading, and final check..."
cd "${PLE_KIT}"
uv run python -m kit check "${ENTRY_DIR}" --env-file "${LOCAL_ENV}"
uv run python eval/run.py "${ENTRY_DIR}" --env-file "${LOCAL_ENV}"
uv run python eval/run.py --artifacts "${ENTRY_DIR}" --env-file "${LOCAL_ENV}"

git -C "${ENTRY_DIR}" add -A
git -C "${ENTRY_DIR}" commit -m "feat(ple-v2): 3-role streaming Pareto harness + 29-task verified dev artifacts" || true
uv run python -m kit check "${ENTRY_DIR}" --env-file "${LOCAL_ENV}"

echo "READY TO PUSH & UPDATE KAGGLE COMMIT SHA:"
git -C "${ENTRY_DIR}" rev-parse HEAD
