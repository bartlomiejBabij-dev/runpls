#!/bin/sh
# Installs runpls, a single file, into ~/.local/bin:
#
#   curl -fsSL https://raw.githubusercontent.com/bartlomiejBabij-dev/runpls/main/install.sh | sh
#
# RUNPLS_BIN  where to put it           (default: ~/.local/bin)
# RUNPLS_URL  where to download it from (default: the latest release)
set -eu

main() {
    url=${RUNPLS_URL:-https://github.com/bartlomiejBabij-dev/runpls/releases/latest/download/runpls.pyz}
    bin=${RUNPLS_BIN:-$HOME/.local/bin}

    command -v python3 >/dev/null 2>&1 || fail "Python 3.9 or newer is needed, and there is no python3"
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
        fail "Python 3.9 or newer is needed, and this is $(python3 --version 2>&1)"

    mkdir -p "$bin"
    # Download next to the target, so that a broken transfer never replaces a working copy.
    temporary=$(mktemp "$bin/.runpls.XXXXXX")
    trap 'rm -f "$temporary"' EXIT
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" -o "$temporary" || fail "could not download $url"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "$temporary" "$url" || fail "could not download $url"
    else
        fail "curl or wget is needed to download $url"
    fi
    version=$(python3 "$temporary" --version) || fail "the download from $url is damaged"
    chmod 755 "$temporary"
    mv "$temporary" "$bin/runpls"

    echo "Installed $version to $bin/runpls"
    case ":$PATH:" in
        *":$bin:"*) echo "Go to a project and type: runpls" ;;
        *) echo "Add $bin to your PATH, for example with: export PATH=\"$bin:\$PATH\"" ;;
    esac
}

fail() {
    echo "runpls: $1" >&2
    exit 1
}

# Called on the last line, so that a download cut in half does not run half a script.
main
