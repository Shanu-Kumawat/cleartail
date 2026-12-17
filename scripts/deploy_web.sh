#!/usr/bin/env bash
set -euo pipefail

# Build web/ against ClearTail's live API Gateway HTTP API and deploy to AWS Amplify Gen 3.
# Owner: Person 2 / Person 4
# Usage:
#   ./scripts/deploy_web.sh                # deploys to preview environment (default)
#   ./scripts/deploy_web.sh production     # deploys to production environment

ENV_NAME="${1:-preview}"
AWS_PROFILE="${AWS_PROFILE:-personal}"
AWS_REGION="${AWS_REGION:-ap-southeast-2}"
VITE_API_BASE_URL="${VITE_API_BASE_URL:-https://lohifh2szi.execute-api.ap-southeast-2.amazonaws.com}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"

echo "Building web/ with VITE_API_BASE_URL=${VITE_API_BASE_URL}..."
(cd "${ROOT_DIR}/web" && VITE_API_BASE_URL="${VITE_API_BASE_URL}" npm run build)

echo "Deploying web/dist to Amplify Gen 3 app 'cleartail' (env=${ENV_NAME}, region=${AWS_REGION})..."
aws amplifygen3 deploy \
  --app cleartail \
  --env "${ENV_NAME}" \
  --prebuilt "${ROOT_DIR}/web/dist" \
  --profile "${AWS_PROFILE}" \
  --region "${AWS_REGION}"
