#!/bin/bash
# Pack the Generals Online data of the client into the patch trees:
#   GO_Mac_Patch/Assets/Data/genonline_zerohour.gpk
#   GO_Mac_Patch/AssetsGenerals/Data/genonline_generals.gpk
#
# The data and the packer come from the GameClient checkout this repository
# lives in. GAMECLIENT_DIR points to another checkout.
#
# Usage:
#   ./pack_genonline_data.sh
#   GAMECLIENT_DIR=/path/to/GameClient ./pack_genonline_data.sh
set -euo pipefail

cd "$(dirname "$0")"

GAMECLIENT_DIR="${GAMECLIENT_DIR:-../..}"
PACKER="$GAMECLIENT_DIR/GenOnline/tools/pack_genonline_data.py"
PACK_TAG="mac"

if [[ ! -f "$PACKER" ]]; then
  echo "missing $PACKER — set GAMECLIENT_DIR to the GameClient checkout" >&2
  exit 1
fi

pack_game() {
  local game="$1"
  local tree="$2"
  local data_dir="$tree/Data"

  if [[ ! -d "$tree" ]]; then
    echo "missing $tree — run ./download_unpack.sh Patch first" >&2
    exit 1
  fi

  python3 "$PACKER" "$game" "$PACK_TAG" "$data_dir"
  mv -f "$data_dir/genonline_${game}@${PACK_TAG}.gpk" "$data_dir/genonline_${game}.gpk"
  echo "📦 $data_dir/genonline_${game}.gpk"
}

pack_game zerohour GO_Mac_Patch/Assets
pack_game generals GO_Mac_Patch/AssetsGenerals
