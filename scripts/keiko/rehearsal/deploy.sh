#!/usr/bin/env bash
# Run a version's own release.yml deploy job in the VM (release_steps.py):
#   deploy.sh <tag>                      the test bot, with rehearsal.env
#   deploy.sh <tag> --migrations-only    only the migration and Redis steps, no secret
#   deploy.sh <tag> --no-token           every step with no secret: the bot never logs in
. "$(dirname "$0")/lib.sh"
require_root

tag=${1:?usage: deploy.sh <tag> [--migrations-only | --no-token]}
mode=${2:-full}
workflow=$SRC/$tag/.github/workflows/release.yml
[ -f "$workflow" ] || fail "no $workflow: vm.sh push-source <ref> $tag first"
IMAGE=$(image_of_tag "$tag")
docker image inspect "$IMAGE" >/dev/null 2>&1 || fail "no image $IMAGE: build.sh $tag first"

only=""
case "$mode" in
  full) ;;
  --migrations-only | --no-token)
    ENV_FILE=$(vm_only_env)
    [ "$mode" = "--migrations-only" ] && only='migrat|Redis'
    ;;
  *) fail "usage: deploy.sh <tag> [--migrations-only | --no-token]" ;;
esac

export IMAGE NETWORK ENV_FILE CONF VERSION=$tag
out=$(evidence_file "deploy-$tag-${mode#--}")
set +e
{
  say "deploy $tag ($mode) with $IMAGE, commit $(cat "$SRC/$tag/.commit")"
  py release_steps "$workflow" --run ${only:+--only "$only"}
} 2>&1 | tee "$out"
status=${PIPESTATUS[0]}
set -e
if [ "$status" -eq 0 ]; then
  say "ok deploy $tag ($out)"
else
  say "fail deploy $tag ($out)"
  exit 1
fi
