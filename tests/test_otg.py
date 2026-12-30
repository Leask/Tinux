"""Exercise Titan 2 USB handover decisions without a real USB bus."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
import titan2_otg as otg  # noqa: E402


class HandoverTest(unittest.TestCase):
    def test_profile_selection(self):
        import titan2_gpu as menu

        path = Path('no-such-image')
        with self.assertRaisesRegex(ValueError, 'require boot probes'):
            menu.check_bluetooth_kernel(path, True, False, True)
        with self.assertRaisesRegex(ValueError, 'require Bluetooth'):
            menu.check_bluetooth_kernel(path, False, True, True)
        with patch.object(menu, 'check_file') as check:
            menu.check_bluetooth_kernel(path, True, True, True)
            check.assert_called_once_with(path, menu.OTG_HANDOVER)
        self.assertNotIn(menu.OTG_HANDOVER, (menu.BOOT_PROBES, menu.GUARDED_BGF))

    def test_source_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pins = {}
            for name, edits in otg.EDITS.items():
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text('\n'.join(old for old, _ in edits))
                pins[name] = sha256(path.read_bytes()).hexdigest()
            first = root / otg.DRIVER
            last = root / otg.HEADER
            original = first.read_bytes()
            header = last.read_bytes()
            with self.assertRaises(ValueError):
                otg.prepare(root)
            with patch.object(otg, 'PINS', pins):
                last.write_bytes(header + b' ')
                with self.assertRaisesRegex(ValueError, 'unexpected source'):
                    otg.prepare(root)
                self.assertEqual(first.read_bytes(), original)
                last.write_bytes(header)
                otg.prepare(root)
                for name, edits in otg.EDITS.items():
                    for _, new in edits:
                        self.assertIn(new, (root / name).read_text())
                with self.assertRaises(ValueError):
                    otg.prepare(root)

    def test_two_keyboard_cycles(self):
        from otg_cycle import check

        host = 'xhci-mtk 11200000.xhci0: '
        charger = 'mt6375-charger test: OTG boost '
        events = [
            (1, host + 'new USB bus registered'),
            (2, charger + 'on'),
            (3, 'USB HID v1 Keyboard on usb-11200000.xhci0-1/input0'),
            (4, 'usb 1-1: USB disconnect,'),
            (4.1, charger + 'off'),
            (4.3, host + 'USB bus 1 deregistered'),
        ]

        def render(seq, start=0):
            return ''.join(f'[{start + t:9.3f}] {s}\n' for t, s in seq)

        first = render(events)
        second = render(events, 20)
        both = first + second
        self.assertEqual(check(both, 40), [300, 300])
        for bad in (first, first + render(events, 5), both + second,
                    both.replace('OTG boost off', 'unrecognized'),
                    both.replace('Keyboard', 'Mouse'),
                    both + '[29.0] xHCI host not responding',
                    both + '[30.0] HC died; cleaning up',
                    both + '[31.0] could not register xHCI'):
            with self.assertRaises(ValueError):
                check(bad, 60)
        with self.assertRaisesRegex(ValueError, 'wait ten seconds'):
            check(both, 29)

    def test_controller_lifetime(self):
        program = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

enum { USB_ROLE_NONE, USB_ROLE_DEVICE, USB_ROLE_HOST, MTU3_DR_FORCE_DEVICE };
struct device_node { int supply; };
struct device { struct device_node *of_node; struct device *parent; };
struct platform_device { struct device dev; };
struct otg_switch_mtk {
    bool role_sw_used, is_u3_drd, host_session;
    int default_role, current_role;
};
struct ssusb_mtk {
    struct otg_switch_mtk otg_switch;
    int u2_ports, u3_ports;
    struct device *dev;
};
static struct device_node node;
static struct device parent = { .of_node = &node };
static struct platform_device child = { .dev = { .parent = &parent } };
static int nodes, refs, locked, created, retired, gated, released;
static bool wrong_soc, absent, unbound, fail_create, present = true;
static bool of_machine_is_compatible(const char *name) {
    return !strcmp(name, "unihertz,titan2") || !wrong_soc;
}
#define of_property_read_bool(n, key) ((n)->supply)
static struct device_node *of_get_compatible_child(struct device_node *n,
                                                    const char *id) {
    assert(n == &node && !strcmp(id, "mediatek,mtk-xhci"));
    if (absent) return NULL;
    nodes++;
    return n;
}
static void of_node_put(struct device_node *n) {
    assert(n == &node && nodes == 1);
    nodes--;
}
static struct platform_device *of_find_device_by_node(struct device_node *n) {
    assert(n == &node);
    if (!present) return NULL;
    refs++;
    return &child;
}
static struct platform_device *of_platform_device_create(struct device_node *n,
        const char *id, struct device *p) {
    assert(n == &node && !id && p == &parent && !present);
    if (fail_create) return NULL;
    present = true;
    created++;
    return &child;
}
static int of_platform_device_destroy(struct device *d, void *arg) {
    assert(!locked && d == &child.dev && !arg && present && !gated);
    retired++;
    present = false;
    return 0;
}
static void platform_device_put(struct platform_device *p) {
    assert(p == &child && refs == 1);
    refs--;
}
#define device_lock(d) (++locked)
#define device_unlock(d) (--locked)
static bool device_is_bound(struct device *d) {
    assert(d == &child.dev && locked == 1);
    return !unbound;
}
''' + otg.HELPERS + r'''
#define dev_err(...) ((void)0)
#define WRITE_ONCE(dst, val) ((dst) = (val))
#define pm_runtime_put(d) (++released)
#define ssusb_set_force_mode(s, mode) assert((mode) == MTU3_DR_FORCE_DEVICE)
#define switch_port_to_device(s) (++gated)
static void change(struct ssusb_mtk *ssusb, int desired_role) {
    struct otg_switch_mtk *otg_sx = &ssusb->otg_switch;
    int current_role = otg_sx->current_role;
    bool shared = titan2_shared_port(ssusb);
''' + otg.SAME + r'''
    if (desired_role == USB_ROLE_HOST) {
        gated = 0;
''' + otg.ATTACH + r'''
    } else if (current_role == USB_ROLE_HOST) {
''' + otg.DETACH + r'''
        gated++;
    }
    otg_sx->current_role = desired_role;
}
int main(void) {
    struct ssusb_mtk s = {
        .dev = &parent, .u2_ports = 1,
        .otg_switch = { .role_sw_used = true,
            .current_role = USB_ROLE_HOST, .default_role = USB_ROLE_DEVICE }
    };
    assert(titan2_shared_port(&s));
    s.u2_ports++; assert(!titan2_shared_port(&s)); s.u2_ports--;
    s.u3_ports++; assert(!titan2_shared_port(&s)); s.u3_ports--;
    node.supply++; assert(!titan2_shared_port(&s)); node.supply--;
    wrong_soc = true; assert(!titan2_shared_port(&s)); wrong_soc = false;
    change(&s, USB_ROLE_DEVICE);
    assert(!retired && present);
    change(&s, USB_ROLE_HOST);
    assert(!created && present);
    change(&s, USB_ROLE_NONE);
    assert(retired == 1 && gated && !present);
    change(&s, USB_ROLE_DEVICE);
    change(&s, USB_ROLE_HOST);
    change(&s, USB_ROLE_HOST);
    assert(created == 1 && present);
    change(&s, USB_ROLE_DEVICE);
    assert(retired == 2 && !present);
    fail_create = true;
    change(&s, USB_ROLE_HOST);
    assert(!present && gated && s.otg_switch.current_role == USB_ROLE_NONE);
    fail_create = false;
    unbound = true;
    change(&s, USB_ROLE_HOST);
    assert(!present && gated && released == 2 && retired == 3);
    assert(s.otg_switch.current_role == USB_ROLE_NONE);
    unbound = false;
    absent = true;
    change(&s, USB_ROLE_HOST);
    assert(released == 3 && !present);
    absent = false;
    change(&s, USB_ROLE_HOST);
    child.dev.parent = NULL;
    change(&s, USB_ROLE_DEVICE);
    assert(present && !gated && released == 4);
    child.dev.parent = &parent;
    change(&s, USB_ROLE_DEVICE);
    assert(!present && gated && !locked && !refs && !nodes);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'check'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-x', 'c', '-', '-o', out], input=program,
                           text=True, check=True)
            subprocess.run([out], check=True)


if __name__ == '__main__':
    unittest.main()
