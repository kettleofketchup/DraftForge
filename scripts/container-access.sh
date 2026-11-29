#!/usr/bin/env bash
# Let the stacks' container user (uid 1000) write host files bind-mounted into
# the backend.
#
#   scripts/container-access.sh db <db-file>...  a SQLite DB, its WAL/SHM sidecars and their directory
#   scripts/container-access.sh dir <dir>        a directory tree such as backend/media; skipped when missing
#   scripts/container-access.sh remapped         exit 0 when container uid 1000 is a different host uid
#
# Under a rootless engine (podman, rootless Docker) container uid 1000 is a
# subuid on the host, so a file the host user creates or copies in is read-only
# to the backend. This grants that subuid rwx on directories and rw (mask rw) on
# files, only on entries the host user owns. A DB's directory also gets default
# entries so WAL/SHM sidecars either side creates stay writable by both.
# Idempotent. A no-op when the engine is not rootless (container uid 1000 is
# then host uid 1000), when that uid is the host user's, or, with a warning,
# without setfacl.
#
# DF_CONTAINER_HOST_UID overrides the detected host uid; empty skips the grant.
set -euo pipefail

usage="usage: container-access.sh db <db-file>... | dir <dir> | remapped"
mode=${1:?$usage}
shift
case "$mode:$#" in
    db:0 | dir:0) echo "$usage" >&2; exit 2 ;;
    db:*) ;;
    dir:1) [[ -d $1 ]] || exit 0 ;;
    remapped:0) ;;
    *) echo "$usage" >&2; exit 2 ;;
esac
container_uid=${DF_CONTAINER_UID:-1000}

# Print the host uid that container_uid maps to, or nothing when it is not remapped.
mapped_uid() {
    if [[ -n "${DF_CONTAINER_HOST_UID+set}" ]]; then
        echo "$DF_CONTAINER_HOST_UID"
        return
    fi
    command -v docker >/dev/null || return 0
    local opts map start count
    opts=$(docker info --format '{{json .SecurityOptions}}' 2>/dev/null) || return 0
    [[ $opts == *name=rootless* ]] || return 0
    # uid_map rows: <container uid> <host uid> <count>
    if ! { command -v podman >/dev/null && map=$(podman unshare cat /proc/self/uid_map 2>/dev/null); }; then
        IFS=: read -r _ start count < <(grep -E "^($(id -un)|$(id -u)):" /etc/subuid 2>/dev/null) || return 0
        map="0 $(id -u) 1"$'\n'"1 $start $count"
    fi
    awk -v u="$container_uid" '$1 <= u && u < $1 + $3 { print $2 + u - $1; exit }' <<<"$map"
}

uid=$(mapped_uid)
if [[ -z $uid || $uid == "$(id -u)" ]]; then
    [[ $mode != remapped ]]
    exit
fi
[[ $mode == remapped ]] && exit 0
if ! command -v setfacl >/dev/null; then
    echo "warning: setfacl not found; the container user (host uid $uid) may not be able to write $*" >&2
    exit 0
fi

me=$(id -u)
dirs=()
files=()
dir_acl="u:$uid:rwx"
if [[ $mode == db ]]; then
    # SQLite creates sidecars with the DB's mode (0664 once the mask is rw), so
    # these defaults let each side write the sidecars the other one creates.
    dir_acl+=",d:u:$uid:rw-,d:u:$me:rw-"
fi
if [[ $mode == dir ]]; then
    while IFS= read -r -d '' p; do dirs+=("$p"); done < <(find "$1" -user "$me" -type d -print0 2>/dev/null)
    while IFS= read -r -d '' p; do files+=("$p"); done < <(find "$1" -user "$me" -type f -print0 2>/dev/null)
    set --
fi
for db in "$@"; do
    dir=$(dirname -- "$db")
    [[ -O $dir && " ${dirs[*]} " != *" $dir "* ]] && dirs+=("$dir")
    for f in "$db" "$db-wal" "$db-shm"; do
        [[ -f $f && -O $f ]] && files+=("$f")
    done
done

ok=1
if (( ${#dirs[@]} )); then
    setfacl -m "$dir_acl" -- "${dirs[@]}" || ok=0
fi
# An explicit mask: a recomputed one would also pass an inherited group x.
if (( ${#files[@]} )); then
    setfacl -m "u:$uid:rw-,m::rw-" -- "${files[@]}" || ok=0
fi
if (( ! ok )); then
    echo "warning: could not grant host uid $uid write access to $*" >&2
fi
