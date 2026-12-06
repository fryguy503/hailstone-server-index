#!/bin/sh
# Checks hailstone-server-index.txt, signs it with the Hailstone release key and checks the result against the public
# key.
#   HAILSTONE_SIGN  the hailstone_sign tool (default: ../hailstone-client/build/hailstone_sign)
#   RELEASE_KEY     the secret key file (default: ~/.config/hailstone-release/release-key.secret)
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
sign=${HAILSTONE_SIGN:-$here/../hailstone-client/build/hailstone_sign}
key=${RELEASE_KEY:-$HOME/.config/hailstone-release/release-key.secret}
public=af51cb7050125d396bbd4e007e029a58ba8fd78cf0bc0274c5016fe67084f515
if ! python3 "$here/tools/check_index.py" "$here/hailstone-server-index.txt"; then
    echo "tools/check_index.py failed; not signing" >&2
    exit 1
fi
"$sign" sign "$key" "$here/hailstone-server-index.txt"
"$sign" verify "$public" "$here/hailstone-server-index.txt"
