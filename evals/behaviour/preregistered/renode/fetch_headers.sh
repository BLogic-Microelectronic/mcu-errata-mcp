#!/bin/sh
# Pinned device headers for score_renode.py, cloned into $1 (default .renode-headers).
set -eu
dir=${1:-.renode-headers}
mkdir -p "$dir"
get() { [ -d "$dir/$3" ] || git clone -q --depth 1 --branch "$2" "https://github.com/$1" "$dir/$3"; }
get STMicroelectronics/cmsis-device-f4 v2.6.12 f4
get STMicroelectronics/cmsis-device-f1 v4.3.5 f1
get STMicroelectronics/cmsis-device-g0 v1.4.5 g0
get ARM-software/CMSIS_5 5.9.0 cmsis
get NordicSemiconductor/nrfx v4.7.1 nrfx
