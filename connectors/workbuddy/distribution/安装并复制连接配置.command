#!/bin/zsh
set -eu
cd -- "${0:A:h}"
config="$(./kaipai-workbuddy --prepare-workbuddy)"
if [[ -n "$config" ]]; then
  printf '%s' "$config" | /usr/bin/pbcopy
fi
