from ig2 import *
from ig import panel
OUT='/Users/jithinpjoseph/Documents/GitHub/ai-infra-handbook/planning/infographics/out/'
b=[]
b.append(banner('1. The Big Picture: The Boot Journey','the seven stages of a Linux boot, what each stage hands to the next, and how to use symptoms to find where a boot has failed.'))
b.append(cards([
 (1,'&#128421;','Firmware (BIOS/UEFI)','Tests hardware (POST), initialises devices, starts a boot loader.','#efe4fb'),
 (2,'&#128196;','Boot loader (GRUB)','Finds and loads the kernel and initramfs, passes kernel parameters.','#dbe9fd'),
 (3,'&#128039;','Kernel','Initialises CPUs, memory, devices and drivers.','#d6f3f1'),
 (4,'&#128452;','Root filesystem','Mounts the root filesystem, using the initramfs when needed.','#dff3e0'),
 (5,'&#9881;','Start init (PID 1)','The kernel starts the first user-space process (usually systemd).','#fdecd2'),
 (6,'&#128295;','Init starts the system','Mounts, network, logs, container and other units.','#fde0e8'),
 (7,'&#128274;','Login service','getty, SSH or a graphical login becomes available.','#e4e8fb'),
]))
b.append(row(
 panel('From symptoms to the likely stage', table(['What you see','Likely stage to check'],[
  ['No output, no GRUB menu','Stage 1 firmware, or stage 2 boot loader'],
  ['GRUB menu appears, never loads the kernel','Stage 2: config, filesystem or damaged kernel image'],
  ['Kernel boots, cannot find root (`root=UUID`)','Stage 4: initramfs or kernel parameters'],
  ['Reaches systemd, then hangs on a mount','Stage 6: `fstab`, storage or network'],
  ['Boots, but GPU is missing','Stage 3: kernel driver, Secure Boot or firmware'],
 ])+note('In short: first decide which stage the machine reached, then look in the right place.'),'warn'),
 panel('Seeing what happened', term('''
journalctl -k              # kernel messages of this boot
journalctl -k -b -1        # previous boot
dmesg                      # alternative to journalctl -k
cat /proc/cmdline          # parameters the kernel actually got
ps -p 1 -o comm=           # systemd or init?
systemd-analyze            # kernel time vs user-space time
''')+note('Splash screens (`quiet splash`) hide the early stages. You can still read all of it afterwards.'),'c3'),
 keybox('Key takeaway','A Linux boot is a chain of hand-offs. The most useful boot-debugging skill is to decide which stage failed, because that tells you where to look next.'),
 flex=[1.25,1.25,0.75]))
b.append(banner('2. Firmware: BIOS, UEFI and the Hardware Settings That Matter','what firmware does, how BIOS and UEFI boot differ, how GRUB is stored in each case, and the key tools and settings to check.'))
bios = col(
 steps([('POST','Tests and initialises memory and devices (option ROMs such as RAID and NIC cards run).'),
        ('Read the MBR','Reads the first 512 bytes of the disk.'),
        ('Load core.img','The tiny MBR code loads `core.img` from the gap before the first partition (about 1 MiB).'),
        ('Load GRUB','`core.img` understands filesystems, then loads the rest of GRUB (menu, modules, config).')]),
 small('MBR layout (512 bytes)'),
 bar([('446 bytes: boot code',9,'#cfe3ff'),('64 bytes: 4 partition entries',5,'#fde2b5'),('2: 0x55AA',1.5,'#f7c6c6')]),
 note('Boot code is 441 bytes of code plus the 4-byte disk signature. Each partition entry is 16 bytes (4 x 16).'),
 small('BIOS + GPT disk'),
 ul(['GPT supports 128 partitions and disks over 18 exabytes.','GRUB needs a small **BIOS boot partition** (type GUID `21686148-6449-6E6F-744E-656564454649`) to store its core.']))
uefi = col(
 steps([('UEFI firmware','POST, initialises devices, reads GPT.'),
        ('Find the ESP','A VFAT (FAT32) partition, type `EF00`, usually mounted at `/boot/efi`.'),
        ('Load a boot loader','Reads an ordinary `.efi` file, e.g. `EFI/ubuntu/shimx64.efi` or `grubx64.efi`.'),
        ('Start GRUB','Which then loads the kernel and initramfs.')]),
 small('The ESP (EFI System Partition)'),
 tree('''/boot/efi    (VFAT / ESP)
 └─ EFI/
     ├─ ubuntu/   shimx64.efi, grubx64.efi
     ├─ redhat/
     ├─ microsoft/
     └─ BOOT/BOOTX64.EFI   (fallback)'''),
 ul(['UEFI never reads raw sectors, only files.','Boot entries live in **NVRAM** variables (`Boot0003`, `BootOrder`), managed with `efibootmgr`.','Boot menu keys: F11, F12, Esc, F2 or Del at power-up. BMC consoles reach it remotely.']))
b.append(row(panel('BIOS (legacy) boot',bios,'c1'), panel('UEFI boot',uefi,'c2'),
 panel('Useful commands',term('''
[ -d /sys/firmware/efi ] && echo UEFI
efibootmgr -v         # entries, order, paths
sudo efibootmgr -n 0003 # next boot only
lsblk -f | grep -i vfat; findmnt /boot/efi
ls /boot/efi/EFI
sudo mokutil --sb-state   # is Secure Boot on?
bootctl status            # systemd-boot view
''')+red('Remember','The ESP is not the BIOS boot partition. They have different GUIDs, and a system should not have both.')+note('Run these before changing the boot order.'),'c3'),flex=[1,1,0.9]))
tall_page('Boot and Processes: 1.14 Boot: Firmware, GRUB, Kernel, Initramfs (1/3)','AI Infra Handbook, prelims',b,OUT+'linux-boot-1-journey-and-firmware.png',H=2120)
