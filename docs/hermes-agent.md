# NEX Assistant dan Hermes Agent

NEX Assistant memakai [Hermes Agent](https://hermes-agent.nousresearch.com/docs) dari Nous Research (MIT), versi terkunci **0.19.0** dari PyPI. Perilaku di bawah ini diperiksa pada paket tersebut, bukan diasumsikan.

## Mengapa tidak dibundel di ISO

Lisensinya mengizinkan, tetapi NEX OS memakai instalasi opsional per pengguna karena:

- Hermes sering dirilis dan tidak menerima pembaruan keamanan dari Debian.
- Ukurannya sekitar 160 MB dan tidak berguna sebelum provider AI dikonfigurasi.
- Program ini harus dimiliki pengguna, bukan root.

`nex agent install` mengunduh ke `~/.local/share/nex/hermes`. Setiap file dicocokkan dengan hash SHA-256 di `agent/hermes-requirements.txt`.

## Pemakaian

```bash
nex agent install
nex agent setup                              # provider dan model lewat menu Hermes
nex agent setup --local http://127.0.0.1:11434/v1 --model NAMA   # server lokal, misalnya Ollama
nex agent                                    # percakapan
nex agent ask "jelaskan error ini" --file src/main.rs
cargo build 2>&1 | nex agent ask "mengapa gagal?"
nex agent do "buat repo git di folder ini"   # setiap perintah ditinjau
nex agent audit                              # riwayat persetujuan
```

Jendela desktop: menu **NEX Assistant** atau `Super+A`.

## Model keamanan

| Aturan | Cara penegakan |
| --- | --- |
| AI tidak bisa menjalankan apa pun sendiri | Hermes selalu dipanggil dengan `--toolsets clarify`. Tes memeriksa daftar tool yang benar-benar dikirim ke model. |
| Setiap perintah disetujui manusia | Satu gerbang di `nex-agent execute`: tampilkan, peringatkan risiko, tanya, catat. Tanpa terminal, jawabannya selalu tidak. |
| File hanya dibaca bila dipilih | Symlink diikuti dahulu. Kunci SSH, `.env`, profil browser, dan teks berpola token ditolak. |
| Tidak berjalan sebagai root | `nex-agent` dan jendela desktop menolak root. |
| API key tidak ada di kode | Hermes menyimpannya di `~/.hermes`. Token disamarkan di log audit. |
| Bisa dihentikan | Tombol **Stop** mengakhiri seluruh grup proses; `Ctrl+C` di terminal. |
| Mode offline | `nex settings set assistant.offline_only on` menolak model yang tidak berada di localhost. |

Dua temuan yang membentuk desain ini:

1. Di Hermes 0.19, `--toolsets ""` mengaktifkan **semua** tool, termasuk terminal. Karena itu NEX memakai `clarify`, bukan nilai kosong.
2. Mode persetujuan default Hermes adalah `smart`: model AI ikut menilai risiko. `nex agent setup` mengubahnya menjadi `manual`.

## Batasan

- Menjalankan `hermes` langsung berada di luar pengamanan NEX. Mode `manual` Hermes hanya bertanya untuk perintah yang dianggap berbahaya.
- Dengan provider cloud, pertanyaan dan file yang Anda lampirkan dikirim ke provider itu.
- Pertanyaan diteruskan sebagai argumen proses, sehingga pengguna lain di komputer yang sama dapat melihatnya sesaat.
- Deteksi file rahasia memakai pola nama dan isi. Periksa sendiri file sebelum melampirkan.
