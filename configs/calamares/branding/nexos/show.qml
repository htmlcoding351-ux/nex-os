/* NEX OS installer slideshow */
import QtQuick 2.15
import calamares.slideshow 1.0

Presentation {
    id: show

    // The installer's language: English, or Indonesian.
    function tr(en, id) { return Qt.locale().name.substring(0, 2) === "id" ? id : en; }

    function onActivate() { timer.running = true; }
    function onLeave() { timer.running = false; }

    Timer {
        id: timer
        interval: 9000
        repeat: true
        running: false
        onTriggered: show.goToNextSlide()
    }

    component Page: Slide {
        id: page
        property string heading
        property string body
        property string picture
        anchors.fill: parent
        Image { anchors.fill: parent; source: "slide-bg.png"; fillMode: Image.PreserveAspectCrop }
        Column {
            anchors.centerIn: parent
            width: Math.min(parent.width * 0.74, 620)
            spacing: 18
            Image {
                source: page.picture
                width: 88; height: 88
                smooth: true; mipmap: true
                anchors.horizontalCenter: parent.horizontalCenter
            }
            Text {
                text: page.heading
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                font { family: "Inter"; pixelSize: 28; weight: Font.DemiBold }
                color: "#E5E7EB"
            }
            Text {
                text: page.body
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                lineHeight: 1.35
                font { family: "Inter"; pixelSize: 16 }
                color: "#AAB6C3"
            }
        }
    }

    Page { picture: "icon-welcome.png"
        heading: show.tr("Welcome to NEX OS", "Selamat datang di NEX OS")
        body: show.tr("A light, stable system built on Debian 13. Installation takes a few minutes, and you can leave this window open.",
                      "Sistem yang ringan dan stabil, dibuat di atas Debian 13. Pemasangan butuh beberapa menit, dan jendela ini boleh dibiarkan terbuka.") }
    Page { picture: "icon-desktop.png"
        heading: show.tr("Cyber Desktop Experience", "Desktop Bergaya Cyber")
        body: show.tr("XFCE with a dark, consistent look. On older laptops, turn on Performance Mode in NEX Control Center to switch off visual effects.",
                      "XFCE dengan tampilan gelap yang seragam. Di laptop lama, nyalakan Mode Performa di Pusat Kontrol NEX untuk mematikan efek visual.") }
    Page { picture: "icon-developer.png"
        heading: show.tr("Ready for School, Work and Code", "Siap untuk Sekolah, Kerja, dan Coding")
        body: show.tr("LibreOffice, printers, Git, GCC and Python are ready to use. Choose more programs in NEX Welcome.",
                      "LibreOffice, printer, Git, GCC, dan Python siap dipakai. Aplikasi lain bisa dipilih di NEX Welcome.") }
    Page { picture: "icon-tools.png"
        heading: show.tr("Every Setting in One Place", "Semua Pengaturan di Satu Tempat")
        body: show.tr("Open NEX Control Center for the look, updates, security, devices, and Windows next to NEX OS.",
                      "Buka Pusat Kontrol NEX untuk tampilan, update, keamanan, perangkat, dan Windows di sebelah NEX OS.") }
    Page { picture: "icon-assistant.png"
        heading: show.tr("NEX Assistant powered by Hermes Agent", "NEX Assistant dengan Hermes Agent")
        body: show.tr("An optional AI helper for code, Git and Linux. It only reads files you attach, and every command waits for your approval.",
                      "Asisten AI pilihan untuk kode, Git, dan Linux. Ia hanya membaca file yang kamu lampirkan, dan setiap perintah menunggu izinmu.") }
    Page { picture: "icon-privacy.png"
        heading: show.tr("Privacy and Security", "Privasi dan Keamanan")
        body: show.tr("No telemetry. The firewall blocks incoming connections, and security updates install automatically.",
                      "Tanpa telemetri. Firewall memblokir koneksi masuk, dan update keamanan terpasang otomatis.") }
    Page { picture: "icon-everyday.png"
        heading: show.tr("Ready for Everyday Computing", "Siap Dipakai Setiap Hari")
        body: show.tr("Browser, media, documents and tools are included. Find more in the app store.",
                      "Browser, media, dokumen, dan alat sudah ada. Cari aplikasi lain di toko aplikasi.") }
}
