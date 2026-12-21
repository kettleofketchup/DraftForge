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
# entries so WAL/SHM sidecars either side creates stay writable by both, and
# directories created under it later stay traversable. Idempotent, and a re-run
# repairs directories that inherited the older rw- defaults. A no-op when the engine is not rootless (container uid 1000 is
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
    # these defaults let each side write the sidecars the other one creates. The
    # create mode's mask keeps files at rw or less; directories need the x.
    dir_acl+=",d:u:$uid:rwx,d:u:$me:rwx"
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

# Directories created under a DB's directory while its defaults were rw- (a new
# app arriving in a merge) carry u:$uid:rw-, which the container cannot traverse.
if [[ $mode == db ]] && (( ${#dirs[@]} )) && command -v getfacl >/dev/null; then
    while IFS= read -r p; do dirs+=("$p"); done < <(
        find "${dirs[@]}" -mindepth 1 -user "$me" -type d -print0 2>/dev/null |
            xargs -0r getfacl -pn --skip-base -- 2>/dev/null |
            LC_ALL=C awk -v e="default:user:$uid:rw-" '
                function unescape(s,   out, i) {
                    out = ""
                    for (i = 1; i <= length(s); i++) {
                        if (substr(s, i, 1) == "\\" && substr(s, i + 1, 3) ~ /^[0-7][0-7][0-7]$/) {
                            out = out sprintf("%c", (substr(s, i + 1, 1) * 64) + (substr(s, i + 2, 1) * 8) + substr(s, i + 3, 1))
                            i += 3
                        } else if (substr(s, i, 2) == "\\\\") {
                            out = out "\\"
                            i++
                        } else {
                            out = out substr(s, i, 1)
                        }
                    }
                    return out
                }
                /^# file: / { file = unescape(substr($0, 9)); next }
                { sub(/\t.*/, "") }
                $0 == e { print file }'
    )
fi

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
