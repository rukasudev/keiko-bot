#!/usr/bin/env bash
# Build a version's image inside the VM with the command of release.yml's build job:
# build.sh v1.0.0, after vm.sh push-source origin/release/v1 v1.0.0.
. "$(dirname "$0")/lib.sh"
require_root

tag=${1:?usage: build.sh <tag>}
dir=$SRC/$tag
[ -f "$dir/Dockerfile" ] || fail "no $dir/Dockerfile: vm.sh push-source <ref> $tag first"
IMAGE=$(image_of_tag "$tag")
out=$(evidence_file "build-$tag")

build() {
  say "build $IMAGE from commit $(cat "$dir/.commit")"
  started=$(date +%s)
  (cd "$dir" && docker buildx build --build-arg APPLICATION_ENVIRONMENT=prod -t "$IMAGE" .) || return 1
  say "built in $(( $(date +%s) - started )) s"
  docker image inspect -f 'image {{.Id}}, {{.Os}}/{{.Architecture}}, {{.Size}} bytes' "$IMAGE"
  docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$IMAGE" \
    | grep '^APPLICATION_ENVIRONMENT='
  if [ -f "$dir/app/migrations/snapshot.json" ]; then
    docker run --rm --network none -e APPLICATION_ENVIRONMENT=dev "$IMAGE" \
      python -m app.migrations snapshot --declared > "$EVIDENCE/snapshot-$tag.json" || return 1
    diff "$EVIDENCE/snapshot-$tag.json" "$dir/app/migrations/snapshot.json" || return 1
    say "the image's declared structure equals the source's snapshot.json"
  else
    docker run --rm --network none "$IMAGE" python -c 'import sys; print(sys.version)' || return 1
    say "$tag has no app/migrations: a release.yml with the migration check cannot deploy it"
  fi
}

if build 2>&1 | tee "$out"; [ "${PIPESTATUS[0]}" -eq 0 ]; then
  say "ok build $tag ($out)"
else
  say "fail build $tag ($out)"
  exit 1
fi
