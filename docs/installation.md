# Memasang NEX OS

> NEX OS 0.1 masih **Alpha**. Cadangkan data Anda dan jangan pasang di komputer yang penting.

## Kebutuhan

| | Minimum | Disarankan |
| --- | --- | --- |
| CPU | x86_64, 2 core | 4 core |
| RAM | 2 GB | 4 GB atau lebih |
| Disk | 20 GB | 40 GB atau lebih |
| Layar | 1366 × 768 | 1920 × 1080 |

## 1. Periksa ISO dan buat USB

```bash
sha256sum -c nex-os-0.1.0-alpha-xfce-amd64.iso.sha256
lsblk                       # cari nama USB Anda, misalnya /dev/sdX
sudo dd if=nex-os-0.1.0-alpha-xfce-amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

`dd` menghapus seluruh isi USB. Pastikan nama perangkatnya benar. Di Windows, gunakan Rufus dalam mode *DD Image* atau balenaEtcher.

## 2. Coba dulu

Boot dari USB dan pilih **Start NEX OS**. Sesi live tidak mengubah disk. Akun live adalah `nex` dengan password `live`. Uji Wi-Fi, suara, touchpad, dan kecerahan layar sebelum memasang.

## 3. Pasang

Buka **Install NEX OS** di desktop. Tidak ada pilihan partisi yang dipilih otomatis. **Erase disk** menghapus seluruh disk yang dipilih; **Manual partitioning** untuk dual boot. Centang **Encrypt system** untuk enkripsi disk.

## 4. Setelah instalasi

```bash
nex update                  # pasang pembaruan
nex doctor                  # periksa kesehatan sistem
rustup default stable       # pasang toolchain Rust resmi
nex agent install           # opsional: NEX Assistant
nex settings set performance_mode on   # untuk laptop lama
```

Aplikasi opsional dari Debian: `sudo apt install libreoffice gimp nodejs docker.io flatpak`. VSCodium, VS Code, dan JetBrains Toolbox tidak ada di Debian; ambil dari situs resminya.

## Memasang desktop lain

Paket ada di `output/packages` hasil build:

```bash
sudo apt install ./nex-desktop-mate_0.1.0_all.deb     # atau cinnamon, kde, gnome
```

Keluar, lalu pilih sesi di layar login. GNOME dan KDE membawa display manager sendiri dan akan menanyakan mana yang dipakai.

## VirtualBox

Tipe *Debian (64-bit)*, RAM 4 GB, 2 CPU, disk 25 GB, *Graphics Controller* VMSVGA, memori video 128 MB.

## Bila bermasalah

- Layar hitam: pilih **Start NEX OS (safe graphics)**.
- Desktop gagal muncul: pilih **recovery mode**, lalu jalankan `nex doctor`.
- Membuka port firewall: ubah `/etc/nex/firewall.d/local.nft`, lalu `sudo systemctl reload nex-firewall`.
