#!/usr/bin/env bash
# Execute a partir de uma cópia confiável do projeto. A chave vem do checkout.
set -euo pipefail
format=${1:-}
version=${2:-}
if [[ ! $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "Uso: $0 {deb|rpm|pacman|AppImage|apk} VERSÃO [--verify-only]" >&2
  exit 2
fi
[[ $# == 2 || ( $# == 3 && $3 == --verify-only ) ]] || exit 2
case $format in
  deb) file="StreamWorks-Hub-$version-amd64.deb" ;;
  rpm|AppImage) file="StreamWorks-Hub-$version-x86_64.$format" ;;
  pacman) file="StreamWorks-Hub-$version-x64.pacman" ;;
  apk) file="StreamWorks-Android-$version.apk" ;;
  *) echo "Formato desconhecido" >&2; exit 2 ;;
esac
root=$(cd "$(dirname "$0")/.." && pwd)
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
cd "$dir"
url="https://github.com/bernardopg/streamworks/releases/download/v$version"
for asset in SHA256SUMS SHA256SUMS.asc "$file"; do
  curl -fsSL --retry 3 --proto '=https' "$url/$asset" -o "$asset"
done
gpg --batch --dearmor -o trusted.gpg "$root/packaging/keys/streamworks-release-key.asc"
gpgv --keyring "$PWD/trusted.gpg" SHA256SUMS.asc SHA256SUMS
awk -v file="$file" '$2 == file {print $1 "  " file}' SHA256SUMS | sha256sum -c --strict -
if [[ ${3:-} == --verify-only ]]; then exit 0; fi
case $format in
  deb) sudo apt-get install "./$file" ;;
  rpm) sudo dnf install "./$file" ;;
  pacman)
    if [[ $version == 1.26.0 ]]; then
      echo 'Dependência http-parser indisponível na 1.26.0. Use yay -S streamworks-bin.' >&2
      exit 1
    fi
    sudo pacman -U "./$file" ;;
  AppImage) install -Dm755 "$file" "$HOME/.local/bin/streamworks-hub" ;;
  apk) adb install -r "$file" ;;
esac
