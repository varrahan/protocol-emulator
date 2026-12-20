#!/usr/bin/env bash
set -euo pipefail

tools_rev=a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd
if [[ ! -e tt ]]; then
    git init -q tt
    git -C tt remote add origin https://github.com/TinyTapeout/tt-support-tools.git
fi
if [[ -d tt/.git ]] && ! git -C tt rev-parse --verify -q HEAD >/dev/null; then
    git -C tt fetch --depth 1 origin "$tools_rev"
    git -C tt checkout -q --detach FETCH_HEAD
fi
if [[ $(git -C tt rev-parse HEAD) != "$tools_rev" ]]; then
    echo "Expected tt-support-tools at $tools_rev. Check the existing tt/ checkout." >&2
    exit 1
fi

[[ -x .venv/bin/python ]] || uv venv --python /usr/bin/python3 .venv
uv pip install --python .venv/bin/python -r test/requirements.txt -r tt/requirements.txt \
    "librelane==$LIBRELANE_VERSION"
[[ ${1:-} == --asic ]] || exit 0

# These match tt-gds-action@ttihp27a and LibreLane's IHP PDK hash.
pdk_rev=e73adb4045731ddec21634146d536380057f6a26
image_sha=4e70dd3d09b167c9e607f7611b9132d6b16ce5ebd6e447acb7e471db263521d7
bundle=".tools/librelane-$LIBRELANE_VERSION"
image="$bundle.AppImage"
if [[ $(uname -m) != x86_64 ]]; then
    echo 'The pinned LibreLane package is for x86-64 Linux.' >&2
    exit 1
fi
for tool in bwrap unsquashfs curl; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

# Precheck pins different versions of KLayout and Yosys from tt_tool.py.
[[ -x .venv-precheck/bin/python ]] || uv venv --python /usr/bin/python3 .venv-precheck
uv pip install --python .venv-precheck/bin/python -r tt/precheck/requirements.txt
mkdir -p "$PDK_ROOT" .tools
ciel enable --pdk "$PDK" "$pdk_rev"

if [[ ! -L "$bundle/entrypoint" ]]; then
    curl -fL --retry 3 -C - -o "$image" \
        "https://github.com/librelane/librelane/releases/download/$LIBRELANE_VERSION/librelane-devshell-x86_64.AppImage"
    echo "$image_sha  $image" | sha256sum -c -
    chmod +x "$image"
    unsquashfs -no-progress -o "$("$image" --appimage-offset)" -d "$bundle" "$image"
fi
bash scripts/eda.sh librelane --version
