"""The settings of NEX OS: shown by NEX Control Center and found by NEX Search."""
from gi.repository import GLib


def N_(text):  # marks text that is translated where it is shown
    return text


WEB = "https://htmlcoding351-ux.github.io/nex-os/docs/"
# Page: icon, title and rows. A row has a title, what it does, extra words for the
# search, the command, and whether the command needs a terminal.
PAGES = {
    "home": ("nex-logo", N_("Overview"), []),
    "look": ("preferences-desktop-wallpaper", N_("Look"), [
        (N_("Taskbar layouts with pictures"), N_("Choose where the menu, the programs and the clock are"), "panel dock pill bar", ["nex-taskbar"], False),
        (N_("Displays"), N_("Resolution, second monitor and projector"), "monitor layar proyektor hdmi resolusi", ["xfce4-display-settings"], False),
        (N_("Fonts, icons and themes"), N_("All details of the look"), "font ikon tema huruf", ["xfce4-appearance-settings"], False),
        (N_("Other desktop"), N_("Add MATE, Cinnamon, KDE Plasma or GNOME"), "mate cinnamon kde gnome", ["nex-welcome", "--page", "desktop"], False),
    ]),
    "devices": ("computer", N_("Devices"), [
        (N_("Internet and Wi-Fi"), N_("Saved networks, VPN and DNS"), "wifi jaringan network vpn dns", ["nm-connection-editor"], False),
        ("Bluetooth", N_("Headphones, mouse, keyboard and phone"), "headset bluetooth", ["blueman-manager"], False),
        (N_("Clipboard history"), N_("What you copied before. Super+V opens it"), "clipboard salin tempel copy paste clipman", ["xfce4-clipman-settings"], False),
        (N_("Sound"), N_("Speaker, microphone and volume of each program"), "suara audio mikrofon volume", ["pavucontrol"], False),
        (N_("Mouse and touchpad"), N_("Speed, tapping and scrolling"), "touchpad kursor", ["xfce4-mouse-settings"], False),
        (N_("Keyboard"), N_("Shortcuts and layout"), "keyboard shortcut pintasan", ["xfce4-keyboard-settings"], False),
        (N_("Power and battery"), N_("Sleep, screen off and lid"), "baterai suspend tidur battery", ["xfce4-power-manager-settings"], False),
        (N_("Printers"), N_("Add a printer or see the waiting pages"), "printer cetak print", ["system-config-printer"], False),
        (N_("Graphics card"), N_("Drivers, faster GPU and external GPU"), "gpu nvidia amd intel vga driver egpu", ["nex-gpu"], True),
        (N_("Laptop check"), N_("Try Wi-Fi, sound, camera and screen, and write a report"), "tes hardware kamera", ["nex-check"], False),
    ]),
    "files": ("nex-backup", N_("My files"), [
        (N_("Back up my files"), N_("To an external disk or a USB drive, with a password if you want"), "backup cadangan salin hardisk usb dokumen foto", ["deja-dup"], False),
        (N_("Bring back lost files"), N_("From a backup made earlier"), "restore kembalikan pulihkan hilang", ["deja-dup", "--restore"], False),
        (N_("Copy text from the screen"), N_("Draw a rectangle around a picture or a video. Super+Shift+T"), "ocr teks gambar scan salin", ["nex-copytext"], False),
        (N_("Record the screen"), N_("A video of the screen, with sound if you want. Super+Shift+R"), "rekam layar video record perekam tutorial", ["nex-record"], False),
        (N_("NEX Studio: screen, webcam, pictures and text in one video"), N_("Arrange several sources, then record them"), "studio obs webcam rekam video streaming", ["nex-studio"], False),
        (N_("Move from Windows"), N_("Copy documents, pictures and bookmarks"), "pindah windows migrasi salin bookmark", ["nex-move"], False),
    ]),
    "update": ("nex-update", N_("Updates and restore"), [
        (N_("Install updates"), N_("Shows what is new and asks first"), "update upgrade pembaruan", ["nex-update"], True),
        (N_("Create a restore point now"), N_("Saves the state of the system, not your documents"), "backup titik pulih timeshift snapshot", ["nex-backup", "create"], True),
        (N_("Return to a restore point"), N_("When an update or a program causes trouble"), "backup titik pulih restore kembali", ["/usr/lib/nex/restore-points"], True),
    ]),
    "security": ("security-high", N_("Security"), [
        (N_("Full security check"), N_("Firewall, updates, encryption, Secure Boot and screen lock"), "keamanan firewall enkripsi", ["nex-doctor", "--security"], True),
        (N_("Change password"), N_("The password of your account"), "sandi kata password passwd", ["passwd"], True),
    ]),
    "boot": ("drive-harddisk", N_("Windows and start menu"), []),
    "apps": ("system-software-install", N_("Apps"), [
        (N_("Search everything"), N_("Programs, files, settings and sums in one box. Super+S"), "cari search hitung kalkulator berkas", ["nex-search"], False),
        (N_("Focus timer"), N_("Study or work without notifications, with breaks"), "fokus pomodoro belajar timer waktu", ["nex-focus"], False),
        (N_("App store"), N_("Find, install and remove programs"), "toko aplikasi software store", ["gtk-launch", "org.gnome.Software"], False),
        (N_("Apps for school, office and coding"), N_("Choose from a short list"), "sekolah kantor coding office", ["nex-welcome", "--page", "tools"], False),
        (N_("Default programs"), N_("Which browser, mail and file manager opens"), "default browser bawaan", ["xfce4-mime-settings"], False),
    ]),
    "assistant": ("nex-assistant", "NEX Assistant", [
        (N_("Open NEX Assistant"), N_("For school, work, daily life and code"), "ai hermes chat asisten", ["nex-assistant"], False),
        (N_("AI model"), N_("Your own API key and base URL, or a model on this computer"), "ai api key url openai model", ["nex-ai-model"], False),
    ]),
    "language": ("preferences-desktop-locale", N_("Language"), []),
    "about": ("help-about", N_("About and help"), [
        (N_("Website and downloads"), WEB.removeprefix("https://"), "web download iso bantuan help", ["xdg-open", WEB], False),
        (N_("Report a problem"), N_("Opens GitHub in the browser"), "bug lapor masalah error", ["xdg-open", "https://github.com/htmlcoding351-ux/nex-os/issues"], False),
        (N_("Find problems"), N_("Checks disk, memory, packages and services"), "doctor kesehatan health masalah", ["nex-doctor"], True),
        (N_("All settings of XFCE"), N_("The settings window of the desktop"), "xfce settings pengaturan", ["xfce4-settings-manager"], False),
    ]),
}
PAGE_WORDS = {  # extra words for the search
    "home": "status health kesehatan", "look": "wallpaper dark light gelap terang blur performa performance theme tema", "devices": "hardware perangkat keras",
    "files": "backup data dokumen documents", "update": "upgrade backup", "security": "firewall antivirus aman", "boot": "dual boot dualboot grub jam clock windows", "apps": "program install pasang",
    "assistant": "ai hermes", "language": "bahasa indonesia english inggris", "about": "version versi help bantuan info",
}


def has(command):
    """Rows of programs that are not installed are left out, as on another desktop."""
    return bool(GLib.find_program_in_path(command[0]))
