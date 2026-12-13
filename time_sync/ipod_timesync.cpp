// Build: brew install libusb pkg-config
//        clang++ -std=c++17 -o ipod_timesync ipod_timesync.cpp $(pkg-config --cflags --libs libusb-1.0)
// Run:   diskutil unmountDisk /dev/diskN    (unmount first; don't eject)
//        sudo ./ipod_timesync [vid:pid]     (default: first Apple 05ac device with a mass-storage interface)
#include <libusb.h>
#include <arpa/inet.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <ctime>

struct __attribute__((packed)) IPodTime {
    uint16_t year, days;            // big-endian
    uint8_t  tz, hour, minute, second, dst, pad[3];
};
struct __attribute__((packed)) CBW {
    uint32_t sig, tag, len;
    uint8_t  flags, lun, cbLen, cb[16];
};
struct __attribute__((packed)) CSW {
    uint32_t sig, tag, residue;
    uint8_t  status;
};

static bool find_msc(libusb_device* dev, int& iface, uint8_t& in, uint8_t& out) {
    libusb_config_descriptor* cfg;
    if (libusb_get_active_config_descriptor(dev, &cfg)) return false;
    bool found = false;
    for (int i = 0; i < cfg->bNumInterfaces && !found; ++i) {
        const libusb_interface_descriptor* a = &cfg->interface[i].altsetting[0];
        if (a->bInterfaceClass != 8 || a->bInterfaceSubClass != 6 || a->bInterfaceProtocol != 0x50)
            continue;                                   // mass storage, SCSI, bulk-only
        in = out = 0;
        for (int e = 0; e < a->bNumEndpoints; ++e) {
            const libusb_endpoint_descriptor& ep = a->endpoint[e];
            if ((ep.bmAttributes & 3) != LIBUSB_TRANSFER_TYPE_BULK) continue;
            (ep.bEndpointAddress & 0x80 ? in : out) = ep.bEndpointAddress;
        }
        if (in && out) { iface = a->bInterfaceNumber; found = true; }
    }
    libusb_free_config_descriptor(cfg);
    return found;
}

int main(int argc, char** argv) {
    unsigned want_vid = 0x05ac, want_pid = 0;
    if (argc > 1 && sscanf(argv[1], "%x:%x", &want_vid, &want_pid) != 2) {
        fprintf(stderr, "usage: %s [vid:pid]   (see: system_profiler SPUSBDataType)\n", argv[0]);
        return 1;
    }

    libusb_context* ctx = nullptr;
    if (libusb_init(&ctx)) { fprintf(stderr, "libusb_init failed\n"); return 1; }
    libusb_device** list;
    ssize_t n = libusb_get_device_list(ctx, &list);

    libusb_device_handle* h = nullptr;
    int iface = -1; uint8_t ep_in = 0, ep_out = 0;
    for (ssize_t i = 0; i < n && !h; ++i) {
        libusb_device_descriptor d;
        if (libusb_get_device_descriptor(list[i], &d)) continue;
        if (d.idVendor != want_vid || (want_pid && d.idProduct != want_pid)) continue;
        if (!find_msc(list[i], iface, ep_in, ep_out)) continue;
        int rc = libusb_open(list[i], &h);
        if (rc) { fprintf(stderr, "open: %s (use sudo)\n", libusb_error_name(rc)); h = nullptr; }
        else printf("Using device %04x:%04x\n", d.idVendor, d.idProduct);
    }
    libusb_free_device_list(list, 1);
    if (!h) { fprintf(stderr, "No usable iPod found.\n"); return 1; }

    int rc = libusb_detach_kernel_driver(h, iface);
    if (rc && rc != LIBUSB_ERROR_NOT_FOUND)
        fprintf(stderr, "detach_kernel_driver: %s\n", libusb_error_name(rc));

    rc = libusb_claim_interface(h, iface);
    if (rc) {
        fprintf(stderr, "claim_interface: %s\n(Run with sudo, and unmount the iPod first.)\n",
                libusb_error_name(rc));
        return 1;
    }

    // Build the time payload (local time, as the Rockbox tool does).
    std::time_t now = std::time(nullptr);
    std::tm lt; localtime_r(&now, &lt);
    IPodTime t{};
    t.year   = htons(1900 + lt.tm_year);
    t.days   = htons(lt.tm_yday);
    t.tz     = (uint8_t)(int8_t)(lt.tm_gmtoff / 900);
    t.hour   = lt.tm_hour; t.minute = lt.tm_min; t.second = lt.tm_sec;
    t.dst    = lt.tm_isdst > 0;

    // SCSI WRITE BUFFER, wrapped in a bulk-only-transport command block.
    CBW cbw{};
    cbw.sig = 0x43425355;               // "USBC"
    cbw.tag = 1;
    cbw.len = sizeof(t);
    cbw.flags = 0x00;                   // host -> device
    cbw.cbLen = 10;
    const uint8_t cdb[10] = {0x3b, 0x01, 0x00, 0x0c, 0x00, 0x00, 0x00, 0x00, 0x0c, 0x00};
    memcpy(cbw.cb, cdb, sizeof(cdb));

    int xfer = 0;
    CSW csw{};
    bool ok =
        libusb_bulk_transfer(h, ep_out, (uint8_t*)&cbw, sizeof(cbw), &xfer, 3000) == 0 &&
        libusb_bulk_transfer(h, ep_out, (uint8_t*)&t, sizeof(t), &xfer, 3000) == 0 &&
        libusb_bulk_transfer(h, ep_in, (uint8_t*)&csw, sizeof(csw), &xfer, 3000) == 0 &&
        csw.sig == 0x53425355 && csw.status == 0;   // "USBS", passed

    libusb_release_interface(h, iface);
    libusb_close(h);
    libusb_exit(ctx);

    puts(ok ? "Time was synced!" : "Sync failed (transfer error or device rejected the command).");
    return ok ? 0 : 1;
}
