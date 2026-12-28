/* NEX OS installer slideshow */
import QtQuick 2.15
import calamares.slideshow 1.0

Presentation {
    id: show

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

    Page { heading: "Welcome to NEX OS"; picture: "icon-welcome.png"
        body: "A light, stable system built on Debian 13. Installation takes a few minutes, and you can leave this window open." }
    Page { heading: "Cyber Desktop Experience"; picture: "icon-desktop.png"
        body: "XFCE with a dark, consistent look. On older laptops, turn on Performance Mode from the menu to switch off visual effects." }
    Page { heading: "Built for Developers"; picture: "icon-developer.png"
        body: "Git, GCC, CMake and Python are ready to use. Add Rust with one command: rustup default stable." }
    Page { heading: "Rust and C Systems Tools"; picture: "icon-tools.png"
        body: "Type nex in a terminal to view your system, check its health, and review updates before they are installed." }
    Page { heading: "NEX Assistant powered by Hermes Agent"; picture: "icon-assistant.png"
        body: "An optional AI helper for code, Git and Linux. It only reads files you attach, and every command waits for your approval." }
    Page { heading: "Privacy and Security"; picture: "icon-privacy.png"
        body: "No telemetry. The firewall blocks incoming connections, and security updates install automatically." }
    Page { heading: "Ready for Everyday Computing"; picture: "icon-everyday.png"
        body: "Browser, media, documents and tools are included. Find more software with: sudo apt install <name>." }
}
