/* nex-hwinfo - low-level hardware report for NEX OS.
 *
 * Written in C because it talks to kernel ioctls and the CPUID instruction
 * directly. Read-only, needs no root, allocates no heap memory.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#define _GNU_SOURCE
#include <cpuid.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/ethtool.h>
#include <linux/sockios.h>
#include <net/if.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef NEX_VERSION
#define NEX_VERSION "dev"
#endif

static bool json;
static bool first_section = true;
static bool first_field;
static bool first_item;

/* ---- output ---------------------------------------------------------- */

/* Print a string as JSON. Hardware strings are untrusted (USB devices choose
 * their own names), so everything outside printable ASCII is escaped. */
static void json_string(const char *s)
{
    putchar('"');
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        if (*p == '"' || *p == '\\')
            printf("\\%c", *p);
        else if (*p < 0x20 || *p >= 0x7f)
            printf("\\u%04x", *p);
        else
            putchar(*p);
    }
    putchar('"');
}

static void plain_string(const char *s)
{
    for (const unsigned char *p = (const unsigned char *)s; *p; p++)
        putchar(*p < 0x20 || *p == 0x7f ? '?' : *p);
}

static void section(const char *key, const char *title)
{
    if (json) {
        printf("%s\n  \"%s\": [", first_section ? "" : ",", key);
        first_section = false;
    } else {
        printf("\n%s\n", title);
    }
    first_item = true;
}

static void item(const char *name)
{
    if (json) {
        printf("%s\n    {\"name\": ", first_item ? "" : ",");
        json_string(name);
    } else {
        fputs("  ", stdout);
        plain_string(name);
        first_field = true;
    }
    first_item = false;
}

static void field(const char *key, const char *value)
{
    if (!value[0])
        return;
    if (json) {
        printf(", \"%s\": ", key);
        json_string(value);
    } else {
        fputs(first_field ? ": " : ", ", stdout);
        printf("%s ", key);
        plain_string(value);
        first_field = false;
    }
}

static void end_item(void) { fputs(json ? "}" : "\n", stdout); }
static void end_section(void)
{
    if (json)
        fputs("\n  ]", stdout);
    else if (first_item)
        puts("  none found");
}

/* ---- sysfs ----------------------------------------------------------- */

/* Read one attribute relative to a directory. Always NUL-terminates buf. */
static bool attr(int dir, const char *path, char *buf, size_t size)
{
    buf[0] = '\0';
    int fd = openat(dir, path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return false;
    ssize_t n;
    do {
        n = read(fd, buf, size - 1);
    } while (n < 0 && errno == EINTR);
    close(fd);
    if (n < 0)
        n = 0;
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == ' '))
        buf[--n] = '\0';
    return n > 0;
}

/* Strict non-negative integer parser. */
static bool number(const char *s, uint64_t *out)
{
    if (*s < '0' || *s > '9')
        return false;
    char *end;
    errno = 0;
    unsigned long long v = strtoull(s, &end, 10);
    if (errno || *end)
        return false;
    *out = v;
    return true;
}

/* Name of the driver bound to a device, from the "driver" symlink. */
static void driver(int dir, const char *link, char *buf, size_t size)
{
    char target[512];
    buf[0] = '\0';
    ssize_t n = readlinkat(dir, link, target, sizeof target - 1);
    if (n <= 0)
        return;
    target[n] = '\0';
    const char *base = strrchr(target, '/');
    snprintf(buf, size, "%.*s", (int)(size - 1), base ? base + 1 : target);
}

typedef void (*visitor)(int dir, const char *name);

/* Call fn for each entry of a class directory, in stable name order. */
static void each(const char *path, visitor fn)
{
    struct dirent **list = NULL;
    int n = scandir(path, &list, NULL, versionsort);
    if (n < 0)
        return;
    for (int i = 0; i < n; i++) {
        if (list[i]->d_name[0] != '.') {
            char full[512];
            int len = snprintf(full, sizeof full, "%s/%s", path, list[i]->d_name);
            if (len > 0 && (size_t)len < sizeof full) {
                int dir = open(full, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
                if (dir >= 0) {
                    fn(dir, list[i]->d_name);
                    close(dir);
                }
            }
        }
        free(list[i]);
    }
    free(list);
}

static void size_text(uint64_t bytes, char *buf, size_t size)
{
    snprintf(buf, size, "%.1f GB", (double)bytes / 1e9);
}

/* ---- sections -------------------------------------------------------- */

static void computer(void)
{
    static const struct { const char *file, *label; } ids[] = {
        {"sys_vendor", "vendor"}, {"product_version", "version"},
        {"board_name", "board"},  {"bios_version", "firmware"},
    };
    char name[128], v[128];
    int dir = open("/sys/class/dmi/id", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    section("computer", "Computer");
    if (dir >= 0) {
        attr(dir, "product_name", name, sizeof name);
        item(name[0] ? name : "unknown");
        for (size_t i = 0; i < sizeof ids / sizeof *ids; i++)
            if (attr(dir, ids[i].file, v, sizeof v))
                field(ids[i].label, v);
        field("boot", access("/sys/firmware/efi", F_OK) == 0 ? "UEFI" : "BIOS");
        end_item();
        close(dir);
    }
    end_section();
}

static void cpu(void)
{
    unsigned int r[12] = {0}, a, b, c, d;
    char brand[49] = "unknown", features[128] = "";
    if (__get_cpuid_max(0x80000000u, NULL) >= 0x80000004u) {
        for (unsigned int i = 0; i < 3; i++)
            __get_cpuid(0x80000002u + i, &r[i * 4], &r[i * 4 + 1], &r[i * 4 + 2], &r[i * 4 + 3]);
        memcpy(brand, r, 48);
        brand[48] = '\0';
    }
    size_t used = 0;
    #define FEATURE(cond, label) do { \
        if ((cond) && used < sizeof features) { \
            int w = snprintf(features + used, sizeof features - used, "%s%s", used ? " " : "", label); \
            if (w > 0) used += (size_t)w; \
        } } while (0)
    if (__get_cpuid(1, &a, &b, &c, &d)) {
        FEATURE(c & bit_SSE4_2, "sse4.2");
        FEATURE(c & bit_AVX, "avx");
        FEATURE(c & bit_AES, "aes");
        FEATURE(c & (1u << 5), "vmx");
        FEATURE(c & (1u << 31), "hypervisor-guest");
    }
    if (__get_cpuid_count(7, 0, &a, &b, &c, &d))
        FEATURE(b & bit_AVX2, "avx2");
    if (__get_cpuid(0x80000001u, &a, &b, &c, &d))
        FEATURE(c & (1u << 2), "svm");
    #undef FEATURE
    char n[24];
    snprintf(n, sizeof n, "%ld", sysconf(_SC_NPROCESSORS_ONLN));
    section("cpu", "Processor");
    item(brand + strspn(brand, " "));
    field("threads", n);
    field("features", features);
    end_item();
    end_section();
}

static void disk(int dir, const char *name)
{
    char v[128], text[64];
    uint64_t sectors;
    if (!strncmp(name, "loop", 4) || !strncmp(name, "ram", 3) || !strncmp(name, "zram", 4) || !strncmp(name, "dm-", 3))
        return;
    if (!attr(dir, "size", v, sizeof v) || !number(v, &sectors) || !sectors || sectors > UINT64_MAX / 512)
        return;
    item(name);
    if (attr(dir, "device/model", v, sizeof v))
        field("model", v);
    size_text(sectors * 512, text, sizeof text);
    field("size", text);
    if (attr(dir, "queue/rotational", v, sizeof v))
        field("type", v[0] == '1' ? "hard disk" : "solid state");
    if (attr(dir, "removable", v, sizeof v) && v[0] == '1')
        field("removable", "yes");
    end_item();
}

static void net(int dir, const char *name)
{
    char v[128], drv[64];
    if (!strcmp(name, "lo") || strlen(name) >= IFNAMSIZ)
        return;
    driver(dir, "device/driver", drv, sizeof drv);
    if (!drv[0])
        return; /* virtual interface */
    item(name);
    field("type", faccessat(dir, "wireless", F_OK, 0) == 0 || faccessat(dir, "phy80211", F_OK, 0) == 0 ? "wi-fi" : "ethernet");
    field("driver", drv);
    int s = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (s >= 0) {
        struct ethtool_drvinfo info = {.cmd = ETHTOOL_GDRVINFO};
        struct ifreq ifr = {0};
        memcpy(ifr.ifr_name, name, strlen(name)); /* length checked above */
        ifr.ifr_data = (void *)&info;
        if (ioctl(s, SIOCETHTOOL, &ifr) == 0) {
            info.fw_version[sizeof info.fw_version - 1] = '\0';
            if (strcmp(info.fw_version, "N/A"))
                field("firmware", info.fw_version);
        }
        close(s);
    }
    if (attr(dir, "operstate", v, sizeof v))
        field("state", v);
    end_item();
}

static void gpu(int dir, const char *name)
{
    char v[64], dev[64], drv[64];
    if (strncmp(name, "card", 4) || strchr(name, '-'))
        return;
    driver(dir, "device/driver", drv, sizeof drv);
    item(name);
    field("driver", drv);
    if (attr(dir, "device/vendor", v, sizeof v) && attr(dir, "device/device", dev, sizeof dev)) {
        char id[132];
        snprintf(id, sizeof id, "%s:%s", v, dev);
        field("pci", id);
    }
    end_item();
}

static void battery(int dir, const char *name)
{
    char v[64], text[32];
    uint64_t full, design;
    if (!attr(dir, "type", v, sizeof v) || strcmp(v, "Battery"))
        return;
    item(name);
    if (attr(dir, "capacity", v, sizeof v))
        field("charge", v);
    if (attr(dir, "status", v, sizeof v))
        field("status", v);
    if (attr(dir, "cycle_count", v, sizeof v))
        field("cycles", v);
    bool ok = (attr(dir, "energy_full", v, sizeof v) && number(v, &full) && attr(dir, "energy_full_design", v, sizeof v) && number(v, &design)) ||
              (attr(dir, "charge_full", v, sizeof v) && number(v, &full) && attr(dir, "charge_full_design", v, sizeof v) && number(v, &design));
    if (ok && design) {
        snprintf(text, sizeof text, "%.0f%%", 100.0 * (double)full / (double)design);
        field("health", text);
    }
    end_item();
}

static void sensor(int dir, const char *name)
{
    char v[64], text[32];
    uint64_t milli;
    if (strncmp(name, "thermal_zone", 12) || !attr(dir, "temp", v, sizeof v) || !number(v, &milli))
        return;
    snprintf(text, sizeof text, "%.1f C", (double)milli / 1000.0);
    if (!attr(dir, "type", v, sizeof v))
        snprintf(v, sizeof v, "%.*s", (int)sizeof v - 1, name);
    item(v);
    field("temperature", text);
    end_item();
}

static void sound(int dir, const char *name)
{
    char drv[64], id[64];
    if (strncmp(name, "card", 4))
        return;
    driver(dir, "device/driver", drv, sizeof drv);
    item(attr(dir, "id", id, sizeof id) ? id : name);
    field("driver", drv);
    end_item();
}

static void camera(int dir, const char *name)
{
    char v[128];
    item(attr(dir, "name", v, sizeof v) ? v : name);
    field("node", name);
    end_item();
}

static void named(int dir, const char *name)
{
    char v[64], drv[64];
    item(name);
    driver(dir, "device/driver", drv, sizeof drv);
    field("driver", drv);
    if (attr(dir, "max_brightness", v, sizeof v))
        field("levels", v);
    end_item();
}

static void list(const char *key, const char *title, const char *path, visitor fn)
{
    section(key, title);
    each(path, fn);
    end_section();
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--json")) {
        json = true;
    } else if (argc == 2 && (!strcmp(argv[1], "--help") || !strcmp(argv[1], "-h"))) {
        puts("Usage: nex-hwinfo [--json | --version]\nShow hardware details without administrator rights.");
        return 0;
    } else if (argc == 2 && !strcmp(argv[1], "--version")) {
        puts("nex-hwinfo " NEX_VERSION);
        return 0;
    } else if (argc != 1) {
        fputs("nex-hwinfo: unknown option. Try --help.\n", stderr);
        return 2;
    }
    if (json)
        putchar('{');
    computer();
    cpu();
    list("graphics", "Graphics", "/sys/class/drm", gpu);
    list("disks", "Disks", "/sys/block", disk);
    list("network", "Network", "/sys/class/net", net);
    list("bluetooth", "Bluetooth", "/sys/class/bluetooth", named);
    list("sound", "Sound", "/sys/class/sound", sound);
    list("cameras", "Cameras", "/sys/class/video4linux", camera);
    list("backlight", "Screen brightness", "/sys/class/backlight", named);
    list("batteries", "Batteries", "/sys/class/power_supply", battery);
    list("sensors", "Temperatures", "/sys/class/thermal", sensor);
    if (json)
        puts("\n}");
    if (fflush(stdout) || ferror(stdout)) {
        perror("nex-hwinfo");
        return 1;
    }
    return 0;
}
