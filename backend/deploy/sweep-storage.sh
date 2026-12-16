#!/bin/sh
# Run from the deployment scheduler with the same image and configuration as the services.
set -eu
: "${PODGEN_CONFIG_DIR:?Set the absolute private configuration directory}"
: "${PODGEN_RETENTION_DAYS:?Set the recovery and upload safety window}"
for file in worker.json sweep_objects; do
    test -f "$PODGEN_CONFIG_DIR/$file" || { echo "Missing $file" >&2; exit 1; }
done

exec docker compose -f "$(dirname "$0")/compose.yaml" --profile operations run --rm --no-deps -T \
    -v "$PODGEN_CONFIG_DIR/worker.json:/run/secrets/worker.json:ro" \
    -v "$PODGEN_CONFIG_DIR/sweep_objects:/run/secrets/sweep_objects:ro" \
    -e AWS_EC2_METADATA_DISABLED=true -e AWS_SHARED_CREDENTIALS_FILE=/run/secrets/sweep_objects \
    operator python -m podgen.platform_setup_cli sweep-storage --config /run/secrets/worker.json \
    --older-than-days "$PODGEN_RETENTION_DAYS" "$@"
