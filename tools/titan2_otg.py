"""Order the single USB port handover on the pinned Titan 2 board."""

from hashlib import sha256
from pathlib import Path
import sys

DRIVER = 'drivers/usb/mtu3/mtu3_dr.c'
HEADER = 'drivers/usb/mtu3/mtu3.h'
PINS = {
    DRIVER: 'af1fc2d22f02190c139465c3aefb6f3b8920dcac1dd3221c89ca7aadfa55f83d',
    HEADER: '40a9684482241e94a6f62d77ee567782be70be57449c362a931b92206d6769c4',
}

HELPERS = r'''/*
 * The only host port shares its PHY with the gadget. Retire the HCD
 * while it can still finish endpoint commands. The Type-C controller
 * owns VBUS independently. Never tear down a multiport controller.
 */
static bool titan2_shared_port(struct ssusb_mtk *ssusb)
{
    struct otg_switch_mtk *otg = &ssusb->otg_switch;

    return ssusb->u2_ports == 1 && !ssusb->u3_ports &&
           otg->role_sw_used && !otg->is_u3_drd &&
           otg->default_role == USB_ROLE_DEVICE &&
           !of_property_read_bool(ssusb->dev->of_node, "vbus-supply") &&
           of_machine_is_compatible("unihertz,titan2") &&
           of_machine_is_compatible("mediatek,mt6878");
}

static int titan2_xhci(struct ssusb_mtk *ssusb, bool start)
{
    struct device *parent = ssusb->dev;
    struct platform_device *pdev;
    struct device_node *node;
    bool found;
    int ret = 0;

    node = of_get_compatible_child(parent->of_node, "mediatek,mtk-xhci");
    if (!node)
        return -ENODEV;

    pdev = of_find_device_by_node(node);
    found = !!pdev;
    if (!found && start)
        pdev = of_platform_device_create(node, NULL, parent);
    of_node_put(node);
    if (!pdev)
        return start ? -ENODEV : 0;

    if (pdev->dev.parent != parent) {
        ret = -EINVAL;
    } else if (start) {
        /* The built-in xHCI driver probes synchronously. */
        device_lock(&pdev->dev);
        if (!device_is_bound(&pdev->dev))
            ret = -ENODEV;
        device_unlock(&pdev->dev);
        if (ret)
            of_platform_device_destroy(&pdev->dev, NULL);
    } else {
        ret = of_platform_device_destroy(&pdev->dev, NULL);
    }

    /* The lookup holds an extra reference. Creation does not. */
    if (found)
        platform_device_put(pdev);
    return ret;
}

'''
WORKER = 'static void ssusb_mode_sw_work(struct work_struct *work)'
HOST = '\t\tswitch_port_to_host(ssusb);\n'
ATTACH = r'''        if (shared) {
            if (titan2_xhci(ssusb, true)) {
                dev_err(ssusb->dev, "could not register xHCI\n");
                ssusb_set_force_mode(ssusb, MTU3_DR_FORCE_DEVICE);
                switch_port_to_device(ssusb);
                WRITE_ONCE(otg_sx->current_role, USB_ROLE_NONE);
                pm_runtime_put(ssusb->dev);
                return;
            }
            otg_sx->host_session = true;
        }
'''
DEVICE = '\t\tif (current_role == USB_ROLE_HOST) {\n'
DETACH = r'''            if (shared && otg_sx->host_session) {
                if (titan2_xhci(ssusb, false)) {
                    dev_err(ssusb->dev, "could not retire xHCI\n");
                    pm_runtime_put(ssusb->dev);
                    return;
                }
                otg_sx->host_session = false;
            }
'''
SAME = r'''    if (current_role == desired_role) {
        /* Probe begins in host mode, even with no cable. */
        if (shared && desired_role == USB_ROLE_HOST)
            otg_sx->host_session = true;
        return;
    }'''


def kernel_indent(source: str) -> str:
    """Convert leading four-space indentation to kernel nesting."""
    lines = []
    for line in source.splitlines(keepends=True):
        prefix = len(line) - len(line.lstrip(' '))
        depth, spaces = divmod(prefix, 4)
        lines.append('\t' * depth + line[prefix - spaces:])
    return ''.join(lines)


INCLUDE = '#include <linux/string_choices.h>'
ROLE = '\tenum usb_role current_role = otg_sx->current_role;'
HEADER_FIELD = '\tbool role_sw_used;'
HEADER_DOC = '* @role_sw_used : true when the USB Role Switch is used.'
EDITS = {
    HEADER: [
        (HEADER_DOC, HEADER_DOC + '\n* @host_session: host requested after probe'),
        (HEADER_FIELD, HEADER_FIELD + '\n\tbool host_session;'),
    ],
    DRIVER: [
        (INCLUDE, '#include <linux/of_platform.h>\n'
         '#include <linux/platform_device.h>\n' + INCLUDE),
        (WORKER, kernel_indent(HELPERS) + WORKER),
        ('desired_role = otg_sx->desired_role;',
         'desired_role = READ_ONCE(otg_sx->desired_role);'),
        ('otg_sx->desired_role = role;',
         'WRITE_ONCE(otg_sx->desired_role, role);'),
        (ROLE, ROLE + '\n\tbool shared = titan2_shared_port(ssusb);'),
        ('\tif (current_role == desired_role)\n\t\treturn;',
         kernel_indent(SAME)),
        ('\tpm_runtime_get_sync(ssusb->dev);',
         '\tif (pm_runtime_resume_and_get(ssusb->dev) < 0) {\n'
         '\t\tdev_err(ssusb->dev, "role switch resume failed\\n");\n'
         '\t\treturn;\n\t}'),
        (HOST, HOST + kernel_indent(ATTACH)),
        (DEVICE, DEVICE + kernel_indent(DETACH)),
        ('cancel_work_sync(&otg_sx->dr_work);',
         'disable_work_sync(&otg_sx->dr_work);'),
    ],
}


def prepare(root: Path) -> None:
    """Check both inputs before touching the disposable guest source."""
    prepared = {}
    for name, digest in PINS.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'expected regular file {name}')
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f'unexpected source for {name}')
        source = data.decode('utf-8')
        for old, new in EDITS[name]:
            if source.count(old) != 1:
                raise ValueError(f'unexpected layout for {name}')
            source = source.replace(old, new)
        prepared[path] = source
    for path, source in prepared.items():
        path.write_text(source, encoding='utf-8')


if __name__ == '__main__':
    prepare(Path(sys.argv[1]))
