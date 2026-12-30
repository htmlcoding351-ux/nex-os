# NEX Assistant dan Hermes Agent

NEX Assistant memakai [Hermes Agent](https://hermes-agent.nousresearch.com/docs) dari Nous Research (MIT), versi terkunci **0.19.0** dari PyPI. Perilaku di bawah ini diperiksa pada paket tersebut, bukan diasumsikan.

## Sudah ada di ISO

Sejak 0.2, paket `nex-hermes` memasang Hermes di `/usr/lib/nex/hermes`, jadi tersedia di mode live dan setelah instalasi tanpa mengunduh apa pun. Isinya paket asli dari PyPI; setiap file dicocokkan dengan hash SHA-256 di `agent/hermes-requirements.txt` saat paket dibangun. Folder itu milik root dan hanya bisa dibaca pengguna. Prosesnya tetap berjalan sebagai pengguna yang login, tidak pernah sebagai root.

Yang tidak ikut adalah **model AI**. Klik **Choose AI model** di NEX Assistant (atau **AI Model** di Settings), lalu isi base URL, API key, dan model. Provider apa saja yang kompatibel dengan API OpenAI bisa dipakai, juga Ollama dan LM Studio di komputer sendiri. Untuk masuk dengan akun provider, pilih **Sign in with an account instead** atau jalankan `nex agent setup`. NEX OS tidak menyertakan akun atau API key.

Hermes tidak menerima pembaruan keamanan dari Debian. Versi barunya datang bersama rilis NEX OS. `nex agent install` memasang salinan terpisah di `~/.local/share/nex/hermes` dan salinan itu didahulukan.

## Pemakaian

```bash
nex agent setup                              # provider dan model lewat menu Hermes
nex agent setup --local http://127.0.0.1:11434/v1 --model NAMA   # server lokal, misalnya Ollama
nex agent setup --url https://api.example.com/v1 --model NAMA --key-stdin < file-key   # provider sendiri
nex agent                                    # percakapan
nex agent ask "jelaskan error ini" --file src/main.rs
cargo build 2>&1 | nex agent ask "mengapa gagal?"
nex agent do "buat repo git di folder ini"   # setiap perintah ditinjau
nex agent audit                              # riwayat persetujuan
```

Jendela desktop: menu **NEX Assistant** atau `Super+A`. Sejak 0.10:

- Jawaban tampil sambil ditulis, dengan judul, daftar, tabel, dan blok kode. Kalau gagal, penyebabnya dijelaskan (key salah, saldo habis, model tidak ada, tidak ada internet) dan pertanyaannya bisa dicoba lagi.
- Model yang menjawab dan tempatnya (di komputer ini atau nama provider) tertulis di atas.
- Lampiran: berkas teks, PDF, Word, Excel, PowerPoint, dan OpenDocument. Teksnya diambil di komputer sendiri dengan `pdftotext` dan LibreOffice; dokumen panjang dipotong di `assistant.max_file_kib` dan AI diberi tahu. Hasil scan tidak punya teks; pakai **Salin teks dari layar** (`Super+Shift+T`).
- Percakapan sebelumnya bisa dibuka lagi, dilanjutkan, atau dihapus. Semuanya tersimpan di `~/.hermes`.
- Setelah perintah yang disetujui selesai, hasilnya terlihat di jendela. Hasil itu baru dikirim ke AI kalau tombol **Kirim hasilnya ke asisten** ditekan.

`nex agent history`, `nex agent show ID`, dan `nex agent forget ID` melakukan hal yang sama di terminal.

## Penghubung ke Hermes

Baris perintah Hermes baru mencetak jawaban setelah lengkap, tidak menyebut penyebab kegagalan, dan menunggu dua menit kalau model bertanya balik. Karena itu `nex-agent` menjalankan `/usr/lib/nex/assistant/bridge.py` dengan Python milik Hermes. Berkas itu memulai baris perintah yang sama, meneruskan potongan jawaban, menghapus semua tool, dan memakai instruksi NEX OS sebagai pesan sistem. Kalau versi Hermes tidak cocok, `nex-agent` kembali memakai baris perintah biasa dengan `--toolsets clarify`.

## Model keamanan

| Aturan | Cara penegakan |
| --- | --- |
| AI tidak bisa menjalankan apa pun sendiri | Hermes selalu dipanggil dengan `--toolsets clarify`, dan penghubung menghapus tool terakhir itu juga. Tes memeriksa daftar tool yang benar-benar dikirim ke model. |
| Setiap perintah disetujui manusia | Satu gerbang di `nex-agent execute`: tampilkan, peringatkan risiko, tanya, catat. Tanpa terminal, jawabannya selalu tidak. |
| File hanya dibaca bila dipilih | Symlink diikuti dahulu. Kunci SSH, `.env`, profil browser, dan teks berpola token ditolak, juga di pertanyaan yang ditempel. Pengguna bisa memilih **Tetap kirim**. |
| Tidak berjalan sebagai root | `nex-agent` dan jendela desktop menolak root. |
| API key tidak ada di kode | Hermes menyimpannya di `~/.hermes`. Key untuk base URL sendiri ada di `~/.hermes/.env`, hanya terbaca pemiliknya, dan tidak pernah menjadi argumen proses. Token disamarkan di log audit. |
| Key tidak bocor ke provider lain | Key lama dihapus sebelum alamat baru disimpan. `http://` hanya diterima untuk komputer ini dan jaringan lokal. |
| Bisa dihentikan | Tombol **Stop** mengakhiri seluruh grup proses; `Ctrl+C` di terminal. |
| Mode offline | `nex settings set assistant.offline_only on` menolak model yang tidak berada di localhost. |

Dua temuan yang membentuk desain ini:

1. Di Hermes 0.19, `--toolsets ""` mengaktifkan **semua** tool, termasuk terminal. Karena itu NEX memakai `clarify`, bukan nilai kosong.
2. Mode persetujuan default Hermes adalah `smart`: model AI ikut menilai risiko. `nex agent setup` mengubahnya menjadi `manual`.

## Batasan

- Menjalankan `hermes` langsung berada di luar pengamanan NEX. Mode `manual` Hermes hanya bertanya untuk perintah yang dianggap berbahaya.
- Dengan provider cloud, pertanyaan dan file yang Anda lampirkan dikirim ke provider itu.
- `nex agent ask "..."` di terminal terlihat sesaat di daftar proses. Jendela desktop dan `nex agent ask -` mengirimnya lewat pipa.
- Deteksi file rahasia memakai pola nama dan isi. Periksa sendiri file sebelum melampirkan.
