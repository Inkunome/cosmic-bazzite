# Allow build scripts to be referenced without being copied into the final image
FROM scratch AS ctx
COPY build_files /

# The Rust compiler that the widget program's source pins (its rust-toolchain.toml: 1.76.0): Fedora's compiler is
# too new for crates its lock file holds. Pinned by digest; only its toolchain folder is used, by the next stage.
FROM docker.io/library/rust:1.76.0-slim-bookworm@sha256:4d97e2a4297727a5fb59ce5cfebb0bfd06c97311737e473466671c08159d3130 AS rust

# The widget program (eww), built from its pinned upstream source with the repository's patch (build_files/build-eww.sh),
# on the same base as the image so that it links against the libraries it runs with. This stage is discarded: only its
# /out folder is copied into the image, none of its build tools.
FROM ghcr.io/ublue-os/bazzite-gnome:stable AS eww
## Parallel compile jobs; empty means one per processor. A local build can pass --build-arg EWW_BUILD_JOBS=4.
ARG EWW_BUILD_JOBS=""
# The Rust mount point sits at the root: /opt is a link to a folder the base image does not have, and an older container runtime refuses to mount there.
RUN --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=bind,from=rust,source=/usr/local/rustup/toolchains/1.76.0-x86_64-unknown-linux-gnu,target=/rust \
    --mount=type=tmpfs,dst=/tmp \
    /ctx/build-eww.sh

# Base Image
FROM ghcr.io/ublue-os/bazzite-gnome:stable

## Short commit the image was built from. Passed by `just build` from a clean
## working tree; empty for dirty trees and for CI, which sets this label itself.
ARG SHA_HEAD_SHORT=""
LABEL org.opencontainers.image.revision="${SHA_HEAD_SHORT}"

## Other possible base images include:
# FROM ghcr.io/ublue-os/bazzite:latest
# FROM ghcr.io/ublue-os/bluefin-nvidia:stable
# 
# ... and so on, here are more base images
# Universal Blue Images: https://github.com/orgs/ublue-os/packages
# Fedora base image: quay.io/fedora/fedora-bootc:41
# CentOS base images: quay.io/centos-bootc/centos-bootc:stream10

### [IM]MUTABLE /opt
## Some bootable images, like Fedora, have /opt symlinked to /var/opt, in order to
## make it mutable/writable for users. However, some packages write files to this directory,
## thus its contents might be wiped out when bootc deploys an image, making it troublesome for
## some packages. Eg, google-chrome, docker-desktop.
##
## Uncomment the following line if one desires to make /opt immutable and be able to be used
## by the package manager.

# RUN rm /opt && mkdir /opt

### MODIFICATIONS
## make modifications desired in your image and install packages by modifying the build.sh script
## the following RUN directive does all the things required to run "build.sh" as recommended.

## The patched widget program from the `eww` stage: /usr/bin/eww, /usr/bin/eww-wayland and its licence.
COPY --from=eww /out/ /

RUN --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=cache,dst=/var/cache \
    --mount=type=cache,dst=/var/log \
    --mount=type=tmpfs,dst=/tmp \
    /ctx/build.sh
    
### LINTING
## Verify final image and contents are correct.
RUN bootc container lint
