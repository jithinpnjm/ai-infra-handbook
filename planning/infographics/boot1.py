from ig import *
cells = []
cells.append(panel('1. The seven stages: each stage is one hand-off', flow([
 ('Firmware','BIOS or UEFI runs POST, finds a boot loader'),
 ('Boot loader','GRUB finds kernel and initramfs, passes parameters'),
 ('Kernel','Initialises CPUs, memory, devices, drivers'),
 ('Root filesystem','Kernel mounts root, using the initramfs if needed'),
 ('init (PID 1)','Kernel starts the first user-space process'),
 ('System start','init mounts filesystems, network, services'),
 ('Login','getty, SSH or graphical login becomes available'),
]), 'c2', 'grid-column:1/3'))
cells.append(panel('2. Symptom to likely stage', table(['What you see','Stage to check'], [
 ['No output, no GRUB menu','1 Firmware, or 2 boot loader'],
 ['GRUB menu, kernel never loads','2 Config or damaged kernel image'],
 ['Kernel cannot find root (`root=UUID`)','4 initramfs or kernel parameters'],
 ['Reaches systemd, then hangs','6 `fstab`, storage or network'],
 ['Boots, but GPU is missing','3 Kernel driver, Secure Boot or firmware'],
]) + '<h3 style="font-size:31px;margin-top:6px">Who runs each stage, and where it lives</h3>' + table(['Stage','Runs','Lives in'], [
 ['1 Firmware','BIOS: MBR. UEFI: ESP','Flash, disk, NVRAM'],
 ['2 Boot loader','GRUB 2, systemd-boot','`/boot/grub`, ESP'],
 ['3 Kernel','`vmlinuz` + parameters','`/boot/vmlinuz-*`'],
 ['4 Root fs','initramfs, then real root','`/boot/initrd.img-*`'],
 ['5-6 init','systemd (PID 1)','`/sbin/init`'],
]), 'warn'))
cells.append(panel('3. Seeing what happened (commands)', term('''
journalctl -k                 # kernel messages of this boot
journalctl -k -b -1           # previous boot (needs persistent journal)
dmesg                         # alternative to journalctl -k
cat /proc/cmdline             # parameters the kernel actually got
ps -p 1 -o comm=              # systemd or init?
[ -d /sys/firmware/efi ] && echo "UEFI boot" || echo "legacy BIOS boot"
''') + note('Splash screens (`quiet splash`) hide early stages. You can still read all of it afterwards.'), 'c3') if False else panel('3. Seeing what happened (commands)', term('''
journalctl -k                 # kernel messages of this boot
journalctl -k -b -1           # previous boot (needs persistent journal)
dmesg                         # alternative to journalctl -k
cat /proc/cmdline             # parameters the kernel actually got
ps -p 1 -o comm=              # systemd or init?
[ -d /sys/firmware/efi ] && echo "UEFI boot" || echo "legacy BIOS boot"
efibootmgr -v                 # UEFI entries, order, paths
systemd-analyze               # kernel time vs user-space time
''') + note('Splash screens (`quiet splash`) hide early stages. You can still read all of it afterwards.') + '<h3 style="font-size:31px;margin-top:6px">Why the kernel needs an initramfs</h3>' + ul(['The disk driver is usually a module stored on the very disk the kernel cannot read yet.','The initramfs is a small compressed archive loaded into RAM by the boot loader.','It loads storage drivers, assembles RAID or LVM, unlocks LUKS, then `switch_root` starts the real `init`.','If the initramfs is stale, you land at an `(initramfs)` prompt.']), 'c3'))
pg = page('Linux Boot: The Big Picture', 'Boot and Processes 1.14 (1 of 3)',
 'the seven hand-offs from power button to login, which stage owns which symptom, and where to look first.',
 'grid-template-columns:1fr 1fr;grid-template-rows:auto 1fr', cells,
 ['A boot is a chain of hand-offs.', 'First decide which stage the machine reached, then look in the right place.', 'The kernel watches only PID 1: if init dies, the kernel panics.'])
print(render(pg, '/Users/jithinpjoseph/Documents/GitHub/ai-infra-handbook/planning/infographics/out/linux-boot-1-big-picture.png'))
