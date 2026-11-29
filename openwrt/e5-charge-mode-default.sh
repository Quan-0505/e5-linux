#!/bin/sh
# Restore the charge-only boot gate on upgraded E5 images. Preserve the user's
# independent power-on-supply preference; enabling a service does not start it.
[ "$(cat /etc/e5/device-profile 2>/dev/null)" = e5 ] || exit 0
[ -x /etc/init.d/e5-charge-mode ] || exit 1
/etc/init.d/e5-charge-mode enable
