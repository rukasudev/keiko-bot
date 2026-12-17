#!/usr/bin/env bash
# The rehearsal VM, from the Mac; everything else runs inside it (vm.sh run <script>).
#   vm.sh create                     create and start the VM from lima.yaml
#   vm.sh push-tools                 copy these tools to /opt/keiko-rehearsal/rehearsal
#   vm.sh push-source <ref> <tag>    git archive <ref> into /opt/keiko-rehearsal/src/<tag>
#   vm.sh push-file <path>           a dump, rehearsal.env or rehearsal.conf into /opt/keiko-rehearsal/in (600)
#   vm.sh run <script> [args]        run a rehearsal script as root inside the VM
#   vm.sh pull-evidence <dir>        copy /opt/keiko-rehearsal/evidence to the Mac
#   vm.sh shell | start | stop | destroy
# The VM's name is VM_NAME in $REHEARSAL_CONF (default ~/.keiko/rehearsal.conf), else
# keiko-rehearsal; REHEARSAL_IMAGE names a local copy of lima.yaml's image for create.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(git -C "$HERE" rev-parse --show-toplevel)
CONF_FILE=${REHEARSAL_CONF:-$HOME/.keiko/rehearsal.conf}
NAME=$( (sed -n 's/^VM_NAME=//p' "$CONF_FILE" 2>/dev/null || true) | tail -n 1)
NAME=${NAME:-keiko-rehearsal}
ROOT=/opt/keiko-rehearsal

inside() { limactl shell --workdir / "$NAME" "$@"; }

plain() {
  [[ "$1" =~ ^[A-Za-z0-9._-]+$ && "$1" != *..* ]] || {
    echo "refused: '$1' must be letters, digits, dots, dashes or underscores, without '..'" >&2
    exit 1
  }
}

plain "$NAME"
case "${1:-}" in
  create)
    image=()
    [ -z "${REHEARSAL_IMAGE:-}" ] || image=(--set ".images[0].location = \"$REHEARSAL_IMAGE\"")
    limactl create --name "$NAME" --tty=false ${image[@]+"${image[@]}"} "$HERE/lima.yaml"
    limactl start --tty=false "$NAME"
    inside sudo grubby --update-kernel=ALL --args="arm64.nosve arm64.nosme"
    limactl stop "$NAME"
    limactl start --tty=false "$NAME"
    ;;
  push-tools)
    COPYFILE_DISABLE=1 tar -C "$HERE" --no-mac-metadata --no-xattrs -cf - \
      --exclude '*.example' --exclude '*.md' --exclude lima.yaml --exclude vm.sh --exclude __pycache__ . \
      | inside sudo bash -c "rm -rf $ROOT/rehearsal && mkdir -p $ROOT/rehearsal && tar -x --no-same-owner -C $ROOT/rehearsal && chmod 755 $ROOT/rehearsal/*.sh"
    echo "ok tools in $ROOT/rehearsal"
    ;;
  push-source)
    ref=${2:?usage: vm.sh push-source <ref> <tag>}
    tag=${3:?usage: vm.sh push-source <ref> <tag>}
    plain "$tag"
    commit=$(git -C "$REPO" rev-parse --verify "$ref^{commit}")
    git -C "$REPO" archive --format=tar "$commit" \
      | inside sudo bash -c "rm -rf $ROOT/src/$tag && mkdir -p $ROOT/src/$tag && tar -x --no-same-owner -C $ROOT/src/$tag && echo $commit > $ROOT/src/$tag/.commit"
    echo "ok $ref ($commit) in $ROOT/src/$tag"
    ;;
  push-file)
    path=${2:?usage: vm.sh push-file <path>}
    base=$(basename "$path")
    plain "$base"
    limactl copy "$path" "$NAME:/tmp/$base"
    inside sudo bash -c "mkdir -p $ROOT/in && chmod 700 $ROOT/in && install -m 600 -o root -g root /tmp/$base $ROOT/in/$base && rm -f /tmp/$base"
    echo "ok $base in $ROOT/in (root, 600)"
    ;;
  run)
    script=${2:?usage: vm.sh run <script> [args]}
    plain "$script"
    shift 2
    inside sudo "$ROOT/rehearsal/$script" "$@"
    ;;
  pull-evidence)
    dir=${2:?usage: vm.sh pull-evidence <dir on the Mac>}
    mkdir -p "$dir"
    inside sudo tar -C "$ROOT/evidence" -cf - . | tar -x -C "$dir"
    echo "ok evidence in $dir"
    ;;
  shell) limactl shell "$NAME" ;;
  start) limactl start --tty=false "$NAME" ;;
  stop) limactl stop "$NAME" ;;
  destroy) limactl delete --force "$NAME" ;;
  *) sed -n '2,11p' "$0"; exit 1 ;;
esac
