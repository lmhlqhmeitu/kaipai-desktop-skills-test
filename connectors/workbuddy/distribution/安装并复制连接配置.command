#!/bin/zsh
set -eu
cd -- "${0:A:h}"
config="$(./kaipai-workbuddy --prepare-workbuddy)"
printf '%s' "$config" | /usr/bin/pbcopy
