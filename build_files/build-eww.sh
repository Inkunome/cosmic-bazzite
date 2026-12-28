#!/bin/bash
# The widget program (eww), built from its upstream source with this repository's two patches:
# patches/eww-widget-values-as-arguments.patch: the values of a widget's command reach /bin/sh as positional arguments
# ("$1", "$2", ...) and are never pasted into the command string, so a typed text is never read by a shell;
# patches/eww-late-answer.patch: a running widget program that answers late is waited for, never replaced by a second one.
#
# Runs as root in the Containerfile's `eww` stage. That stage is thrown away: only what this script leaves under /out
# reaches the image, and none of the build tools do.
#
# Pinned: the source (a commit by its full hash, and the SHA-256 of GitHub's archive of that commit, checked before
# anything is extracted), the crates (the source's own Cargo.lock, whose checksums cargo checks; --locked, then
# --frozen once fetched) and the Rust compiler (an image pinned by digest in the Containerfile). Not pinned: the C
# compiler and the GTK development files, which come from Fedora's own repositories, signed by Fedora, at the version
# those repositories hold on the day of the build.
set -euo pipefail

# upstream release v0.6.0: the commit its tag names, and the SHA-256 of GitHub's archive of that commit
EWW_COMMIT=d87c2fdbfdc012e76d229e4e9ea3325bc0f23e89
EWW_ARCHIVE_SHA256=8a7cc1406c88fc354940fb28ec99b9dc6530799393b15fcac9c27920d25950d4
EWW_PATCH=/ctx/patches/eww-widget-values-as-arguments.patch
EWW_ANSWER_PATCH=/ctx/patches/eww-late-answer.patch
# the pinned Rust compiler's folder, mounted read-only by the Containerfile
RUST=/rust

# the base's third-party repositories are left out: the build tools come from Fedora only
dnf5 install -y --setopt=install_weak_deps=False --repo=fedora --repo=updates \
    gcc \
    git-core \
    gtk3-devel \
    gtk-layer-shell-devel \
    libdbusmenu-gtk3-devel

work=$(mktemp -d /var/tmp/eww-build.XXXXXX)
curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -o "$work/eww.tar.gz" \
    "https://github.com/elkowar/eww/archive/$EWW_COMMIT.tar.gz"
echo "$EWW_ARCHIVE_SHA256  $work/eww.tar.gz" | sha256sum --check --strict
tar -xzf "$work/eww.tar.gz" -C "$work" --no-same-owner
src="$work/eww-$EWW_COMMIT"

# every hunk must apply exactly (git apply does no fuzzy matching and changes nothing when one hunk fails), or the
# build stops here
GIT_CEILING_DIRECTORIES="$work" git -C "$src" apply --verbose "$EWW_PATCH" "$EWW_ANSWER_PATCH"

export PATH="$RUST/bin:$PATH" CARGO_HOME="$work/cargo-home" CARGO_TARGET_DIR="$work/target" CARGO_NET_RETRY=3
rustc --version
cargo fetch --locked --manifest-path "$src/Cargo.toml"
# no network from here on; EWW_BUILD_JOBS (a build argument) limits the parallel jobs of a local build
cargo build --frozen --release --manifest-path "$src/Cargo.toml" --package eww --jobs "${EWW_BUILD_JOBS:-$(nproc)}"

bin="$CARGO_TARGET_DIR/release/eww"
"$bin" --version | grep -q -- '-patched' || { echo "the built eww does not report the patched build" >&2; exit 1; }

# The package this replaces installed /usr/bin/eww, a wrapper, in front of eww-wayland and eww-x11. This one build
# serves both display systems; it keeps the name eww-wayland, the process name the session's scripts look for.
install -D -m 0755 "$bin" /out/usr/bin/eww-wayland
cat >/out/usr/bin/eww <<'EOF'
#!/bin/sh
# eww, built by the image from its pinned source with the image's patches (build_files/build-eww.sh in the image's
# repository): a widget's command receives its values as "$1", "$2", ...; the placeholders {} and {0} are not replaced.
exec /usr/bin/eww-wayland "$@"
EOF
chmod 0755 /out/usr/bin/eww
install -D -m 0644 "$src/LICENSE" /out/usr/share/licenses/eww/LICENSE

rm -rf "$work"
