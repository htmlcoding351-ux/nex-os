# Memasang NEX OS

> NEX OS masih **Alpha**. Cadangkan data Anda dan jangan pasang di komputer yang penting.

## Kebutuhan

| | Minimum | Disarankan |
| --- | --- | --- |
| CPU | x86_64, 2 core | 4 core |
| RAM | 2 GB | 4 GB atau lebih |
| Disk | 20 GB | 40 GB atau lebih |
| Layar | 1366 × 768 | 1920 × 1080 |

## 1. Periksa ISO dan buat USB

```bash
sha256sum -c nex-os-0.13.0-alpha-xfce-amd64.iso.sha256
lsblk                       # cari nama USB Anda, misalnya /dev/sdX
sudo dd if=nex-os-0.13.0-alpha-xfce-amd64.iso of=/dev/sdX bs=4M status=progress conv=fsync
```

`dd` menghapus seluruh isi USB. Pastikan nama perangkatnya benar. Di Windows, gunakan Rufus dalam mode *DD Image* atau balenaEtcher.

## 2. Coba dulu

Boot dari USB dan pilih **Try NEX OS** untuk mencoba, atau **Install NEX OS** untuk langsung memasang. Sesi live tidak mengubah disk. Akun live adalah `nex` dengan password `live`. Uji Wi-Fi, suara, touchpad, dan kecerahan layar sebelum memasang.

## 3. Pasang

Buka **Install NEX OS** di desktop. Tidak ada pilihan partisi yang dipilih otomatis. **Erase disk** menghapus seluruh disk yang dipilih, termasuk Windows. Centang **Encrypt system** untuk enkripsi disk.

### Berdampingan dengan Windows (dual boot)

Siapkan dulu dari Windows:

1. **Salin file penting ke disk lain.** Mengubah ukuran partisi selalu punya risiko.
2. Kalau **BitLocker** atau *Device encryption* menyala, simpan *recovery key*-nya, lalu matikan enkripsinya. Partisi yang dienkripsi tidak bisa dikecilkan oleh installer, dan Windows bisa meminta key itu saat dibuka lewat menu NEX OS.
3. Matikan **Fast Startup** (Control Panel, Power Options), lalu pilih **Shut down**, bukan Hibernate.
4. Boot USB dengan mode yang sama seperti Windows: UEFI untuk hampir semua laptop sejak 2012.

Di installer pilih **Install alongside**, klik partisi Windows, lalu geser pembatasnya. Jangan pilih **Erase disk**.

Setelah itu menu boot menampilkan NEX OS dan Windows. Windows menyimpan jam lokal di komputer, jadi NEX OS yang dipasang di sebelahnya memakai jam lokal juga. Kalau NEX OS sudah lama terpasang dan jam Windows meleset, jalankan `sudo timedatectl set-local-rtc 1`.

Kalau komputer langsung masuk Windows, buka menu boot di BIOS/UEFI (biasanya F2, F12, atau Del) dan pilih **nex**.

## 4. Setelah instalasi

**NEX Welcome** terbuka sendiri saat login pertama: bahasa, tampilan, model AI, titik pulih, dan alat coding. Bisa dibuka lagi dari menu.

```bash
nex update                  # pasang pembaruan
nex backup create           # buat titik pulih sendiri
nex doctor                  # periksa kesehatan sistem
rustup default stable       # pasang toolchain Rust resmi
nex agent install           # opsional: NEX Assistant
nex settings set performance_mode on   # untuk laptop lama
```

Aplikasi lain ada di **Software** (toko aplikasi) di dock. Isinya paket Debian. Untuk menambah Flathub, misalnya VSCodium, klik **Turn on Flathub** di NEX Welcome. Flathub dikelola pihak lain, jadi tidak dinyalakan otomatis.

## Memasang desktop lain

Buka **NEX Welcome**, halaman **Desktop**, lalu klik **Pasang**. Atau lewat terminal:

```bash
nex desktop                  # lihat desktop yang terpasang
nex desktop install mate     # atau cinnamon, kde, gnome
nex desktop use xfce         # kembali ke XFCE
nex desktop remove mate
```

Titik pulih dibuat dulu, dan XFCE tetap terpasang. Setelah selesai, keluar lalu masuk lagi. GNOME membawa layar login sendiri (GDM), karena kunci layarnya hanya bekerja dengan itu.

## VirtualBox

Tipe *Debian (64-bit)*, RAM 4 GB, 2 CPU, disk 25 GB, *Graphics Controller* VMSVGA, memori video 128 MB.

## Kembali ke kondisi sebelum update

NEX Update membuat titik pulih sebelum memasang apa pun, dan menyimpan tiga yang terakhir. Untuk kembali, buka **Restore Points** di menu, atau:

```bash
nex backup list
nex backup restore NAMA
```

Program dan setelan sistem kembali ke saat itu, lalu komputer restart. Isi folder home tidak berubah. Kalau sistem tidak bisa menyala, boot dari USB NEX OS, buka **Timeshift**, pilih disk NEX OS, lalu pulihkan dari sana.

Titik pulih disimpan di disk yang sama, jadi bukan pengganti cadangan dokumen. Yang pertama butuh ruang sekitar sebesar sistem (4 GB lebih), berikutnya hanya selisihnya.

## Bila bermasalah

- Layar hitam: pilih **Try NEX OS (safe graphics)** atau **Install NEX OS (safe graphics)**.
- Desktop gagal muncul: pilih **NEX OS Recovery** di menu boot, lihat di bawah.
- Membuka port firewall: ubah `/etc/nex/firewall.d/local.nft`, lalu `sudo systemctl reload nex-firewall`.

## Memperbaiki dual boot

Kalau Windows hilang dari menu boot, atau jam di Windows meleset, buka **Pusat Kontrol NEX > Windows dan menu boot > Periksa dan perbaiki**, atau jalankan `nex boot fix`. Alat ini menulis ulang menu boot, menyimpan jam sebagai waktu lokal seperti Windows, dan mengembalikan file boot cadangan Microsoft kalau tertimpa. Partisi dan file Windows tidak diubah, dan kamu ditanya dulu.

## Pindah dari Windows

Buka **Pindah dari Windows** di menu. Pilih disk Windows, pilih akunnya, lalu klik **Salin**. Dokumen, gambar, video, musik, unduhan, dan bookmark (Chrome, Edge, Brave, Firefox) disalin ke folder *Windows* di tiap tempat. Disk Windows dibuka hanya-baca, dan file yang sudah ada tidak diganti.

Tidak bisa disalin: kata sandi di browser, program Windows, disk yang masih dikunci BitLocker, dan file OneDrive yang belum diunduh.

## Backup file pribadi

Buka **Pusat Kontrol NEX > File saya > Backup file saya**, colok hardisk eksternal atau USB, lalu di **Location** pilih nama disknya (pilihan awalnya Google Drive). Setelah selesai, disk dilepas otomatis dan boleh dicabut. Kalau memakai kata sandi, catat: tanpa kata sandi itu backup tidak bisa dibuka. Untuk mengembalikan file, pilih **Kembalikan file yang hilang**.

## Kalau NEX OS tidak mau menyala

Pilih **NEX OS Recovery** di menu boot, lalu ketik kata sandi akunmu (tidak terlihat saat diketik). Menunya bisa kembali ke titik pulih, memperbaiki paket dan file boot, memperbaiki menu boot dan Windows, mengosongkan ruang disk, dan mereset setelan desktop. Dokumenmu tidak dihapus. Menu yang sama muncul sendiri kalau sistem gagal menyala di tengah jalan. Tersedia sejak 0.9.
