# ARM64 packaging tools for the E5 flash-bundle and Magisk steps.
#
# openwrt/make-flash-bundle.sh and magisk/build.sh both run
# `docker run --platform linux/arm64 e5-private-arm64-tools:3.22` to build
# static arm64 helpers (logdw, e5-modemd, e5-bootctl, ...). That tag used to
# exist only on the author's machine, so CI failed the assemble step with
# docker exit 125 ("Unable to find image"). The workflow builds this tag from
# here before the build job reaches those steps.
#
# Alpine 3.22 arm64 + a static-capable gcc. The scripts already `apk add`
# gcc when it is missing, so this image only pre-installs it to keep the
# packaging runs fast and deterministic.
FROM alpine:3.22
RUN apk add --no-cache gcc musl-dev linux-headers
