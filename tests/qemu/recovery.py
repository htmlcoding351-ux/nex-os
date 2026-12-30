"""Checks of security and recovery, for a new installation and for an updated one."""
import time
from pathlib import Path


def audit(vm, check):
    code, out = vm.sh((Path(__file__).parents[1] / "security/audit.sh").read_text(), 120)
    check("security audit", code == 0, out if code else "")


def recovery(vm, check, guest, password):
    """The boot entry "NEX OS Recovery": a wrong password is refused, the right one opens the menu."""
    guest("recovery is in the first level of the boot menu", "grep -q \"^menuentry 'NEX OS Recovery'\" /boot/grub/grub.cfg && grub-script-check /boot/grub/grub.cfg")
    vm.sh("grub-reboot nex-recovery; sync; systemctl --no-block reboot")
    time.sleep(20)
    vm.wait_shell(600)
    menu = "pgrep -f '^/bin/bash /usr/lib/nex/rescue' >/dev/null"
    check("the recovery menu starts", vm.wait_for(f"{menu} && pgrep -x su", 120), vm.sh("systemctl status rescue emergency --no-pager | tail -20")[1])
    vm.shot("recovery-login")
    vm.type("wrongpassword\n")
    time.sleep(6)
    check("a wrong password is refused", vm.wait_for(f"{menu} && pgrep -x su", 20))
    vm.type(password + "\n")
    check("the password of an administrator opens it", vm.wait_for(f"{menu} && ! pgrep -x su", 30))
    time.sleep(2)
    vm.shot("recovery-menu")
    vm.type("5\n")
    time.sleep(2)
    vm.type("y\n")
    check("the desktop settings are put aside", vm.wait_for("ls -d /home/next/.config/xfce4.old-* && ! test -e /home/next/.config/xfce4", 20))
    vm.type("\n")
    time.sleep(1)
    vm.type("4\n")
    time.sleep(2)
    vm.type("y\n")
    check("disk space is freed", vm.wait_for("! ls /var/cache/apt/archives/*.deb", 60))
    time.sleep(3)
    vm.shot("recovery-work")
    vm.type("\n")
    time.sleep(1)
    vm.type("8\n")
    check("then NEX OS starts normally", vm.wait_for("pgrep -x slick-greeter", 240))
    time.sleep(25)
    vm.type(password + "\n")
    check("the desktop starts like new", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel && test -d /home/next/.config/xfce4", 240))
    time.sleep(10)
    vm.shot("recovery-desktop")
