# shellcheck shell=sh
# Read by startplasma: put NEX defaults ahead of the stock Plasma ones.
XDG_CONFIG_DIRS=/etc/xdg/nex-kde:${XDG_CONFIG_DIRS:-/etc/xdg}
export XDG_CONFIG_DIRS
# Last in the list: only used for programs that are not installed.
XDG_DATA_DIRS=${XDG_DATA_DIRS:-/usr/local/share:/usr/share}:/usr/share/nex/kde
export XDG_DATA_DIRS
