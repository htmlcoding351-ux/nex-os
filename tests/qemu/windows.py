"""A disk that looks like a computer with Windows, for the dual-boot test.

It has the partitions, the file systems and the file names of Windows, but no
Microsoft software: the boot loader only writes a line to the serial port.
The disk is made inside the test machine, never on the computer that runs it.
"""
import base64
import subprocess
import tempfile
from pathlib import Path

HELLO = "FAKE-WINDOWS-STARTED"
EARLY = f"serial --unit=0 --speed=115200\nterminal_output serial\necho {HELLO}\nsleep 99999\n"
# Boot sector code at offset 0x54 of an NTFS partition, loaded at 0x7C00.
SECTOR = r"""
.code16
start:  cli
        xorw %ax, %ax
        movw %ax, %ds
        movw $(0x7c54 + msg - start), %si
        movw $0x3f8, %dx
next:   lodsb
        testb %al, %al
        jz stop
        outb %al, %dx
        jmp next
stop:   hlt
        jmp stop
msg:    .asciz "\r\nFAKE-WINDOWS-STARTED\r\n"
"""


def loader(firmware):
    """The program that stands in for Windows' boot loader."""
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        if firmware == "bios":
            (d / "s.s").write_text(SECTOR)
            subprocess.run(["as", "--32", "-o", d / "s.o", d / "s.s"], check=True)
            subprocess.run(["objcopy", "-O", "binary", "-j", ".text", d / "s.o", d / "out"], check=True)
        else:
            (d / "early").write_text(EARLY)
            subprocess.run(["grub-mkimage", "-O", "x86_64-efi", "-p", "/", "-c", d / "early", "-o", d / "out",
                            "serial", "terminal", "echo", "sleep", "normal"], check=True)
        return (d / "out").read_bytes()


def send(vm, data, path):
    vm.sh(f": > {path}")
    text = base64.b64encode(data).decode()
    for i in range(0, len(text), 60000):  # a multiple of 4
        code, out = vm.sh(f"echo {text[i:i + 60000]} | base64 -d >> {path}")
        assert code == 0, out


def make(vm, firmware):
    """Partitions /dev/vda. Returns the checksums of the files that must survive."""
    send(vm, loader(firmware), "/tmp/loader")
    if firmware == "bios":
        table = "label: dos\n,500M,7,*\n,34G,7\n,600M,27\n"
        system, windows = "/dev/vda1", "/dev/vda2"
    else:
        table = ("label: gpt\n,100M,U,\n,16M,E3C9E316-0B5C-4DB8-817D-F92DF00215AE,\n,34G,EBD0A0A2-B9E5-4433-87C0-68B6B72699C7,\n"
                 ",600M,DE94BBA4-06D1-4D4D-A16A-BFD50179D6AC,\n")
        system, windows = "/dev/vda1", "/dev/vda3"
    recovery = windows[:-1] + str(int(windows[-1]) + 1)
    code, out = vm.sh(f"""set -e
printf '{table}' | sfdisk -q /dev/vda; udevadm settle
mkntfs -q -Q -L Windows {windows}; sleep 2; mkntfs -q -Q -L Recovery {recovery}
mkdir -p /tmp/s /tmp/c
""" + (f"""sleep 2; mkntfs -q -Q -L 'System Reserved' {system}; ntfs-3g {system} /tmp/s
mkdir /tmp/s/Boot; echo bootmgr > /tmp/s/bootmgr; printf 'BCD Windows 10' | iconv -t UTF-16LE > /tmp/s/Boot/BCD
""" if firmware == "bios" else f"""mkfs.vfat -F 32 -n SYSTEM {system} >/dev/null; mount {system} /tmp/s
mkdir -p /tmp/s/EFI/Microsoft/Boot /tmp/s/EFI/Boot; cp /tmp/loader /tmp/s/EFI/Microsoft/Boot/bootmgfw.efi
cp /tmp/loader /tmp/s/EFI/Boot/bootx64.efi; echo BCD > /tmp/s/EFI/Microsoft/Boot/BCD
""") + f"""ntfs-3g {windows} /tmp/c; mkdir -p /tmp/c/Windows/System32/config /tmp/c/Users/Budi/Documents
echo kernel > /tmp/c/Windows/System32/ntoskrnl.exe
head -c 300M /dev/urandom > /tmp/c/Users/Budi/Documents/foto.zip
for i in $(seq 200); do head -c 20000 /dev/urandom > "/tmp/c/Users/Budi/Documents/tugas $i.docx"; done
cd /tmp/c; find . -type f -exec sha256sum {{}} + | sort -k2 > /tmp/files; cd /; umount /tmp/c /tmp/s
""" + (f"""python3 - <<'P'
code = open("/tmp/loader", "rb").read()
with open("{system}", "r+b") as d:
    b = bytearray(d.read(512)); assert b[:2] == b"\\xeb\\x52", b[:4]
    b[0x54:0x54 + len(code)] = code; d.seek(0); d.write(b)
P
""" if firmware == "bios" else f"efibootmgr -q -c -d /dev/vda -p 1 -L 'Windows Boot Manager' -l '\\EFI\\Microsoft\\Boot\\bootmgfw.efi'\n")
                       + "sync; udevadm settle; sha256sum < /tmp/files; wc -l < /tmp/files", 400)
    assert code == 0, out
    return vm.sh("cat /tmp/files")[1]
