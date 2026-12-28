# shellcheck shell=sh
# Read by startplasma: put NEX defaults ahead of the stock Plasma ones.
XDG_CONFIG_DIRS=/etc/xdg/nex-kde:${XDG_CONFIG_DIRS:-/etc/xdg}
export XDG_CONFIG_DIRS
