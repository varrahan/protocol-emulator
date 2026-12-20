#!/usr/bin/env bash
# The AppImage's Nix binaries use absolute paths. Provide /nix for this
# invocation only, even on WSL installations without a system Nix store.
set -euo pipefail
bundle="$PWD/.tools/librelane-$LIBRELANE_VERSION"
if [[ ! -x "$bundle/AppRun" || ! -d "$PDK_ROOT/$PDK" ]]; then
    echo 'Run make setup-asic first.' >&2
    exit 1
fi
mkdir -p .tools/home
exec bwrap --ro-bind /usr /usr --ro-bind /etc /etc --ro-bind /sys /sys \
    --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$bundle/nix" /nix \
    --bind "$PWD" "$PWD" --chdir "$PWD" --setenv HOME "$PWD/.tools/home" \
    --setenv PATH "/usr/bin:/bin:$PWD/.venv/bin" \
    "$bundle/entrypoint" "$@"
