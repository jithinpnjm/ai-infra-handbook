from ig2 import *
from ig import panel
OUT='/Users/jithinpjoseph/Documents/GitHub/ai-infra-handbook/planning/infographics/out/'
# Panel 1
p1 = panel('1. What firmware does before Linux exists', col(
  '<div style="font-size:23px">The firmware (BIOS or UEFI) runs first, long before the Linux kernel starts.</div>',
  cards([(1,'&#9211;','Power-on','You press the power button.','#e4eefc'),
         (2,'&#128190;','Firmware executes','CPU starts the firmware code (BIOS/UEFI) from ROM/flash.','#dbe9fd'),
         (3,'&#9989;','POST','Power-On Self-Test: tests and initialises memory, CPU and hardware.','#dff3e0'),
         (4,'&#128268;','Option ROMs (optional)','Devices like RAID or network cards may run their own firmware.','#fdecd2'),
         (5,'&#128203;','Boot order','Reads the configured boot order (e.g. disk, USB, network/PXE).','#fde9d6'),
         (6,'&#9881;','Hand-off','Starts boot code (BIOS) or an EFI application (UEFI, e.g. GRUB) from the selected device.','#fde0e8')]),
  note('**Important:** the Linux kernel has not started yet. The firmware only initialises hardware and hands control to a boot loader (boot code or an EFI application).')),'c2')
# Panel 4
nv = col(
  '<b style="font-size:24px">How UEFI boot entries work</b>',
  row(col('<div class="fc"><b>NVRAM</b>(UEFI variables)</div>'),
      col('<div class="fc y"><b>Boot0003</b>Label: Ubuntu<br>Path: \\EFI\\ubuntu\\shimx64.efi</div>','<div class="fc y" style="background:#e7dcf7;border-color:#a98bd6"><b>Boot0004</b>Label: Red Hat<br>Path: \\EFI\\redhat\\grubx64.efi</div>'),
      col('<div class="fc"><b>BootOrder</b>(boot sequence)<br>1. Boot0003<br>2. Boot0004<br>3. Boot0001</div>'),flex=[0.8,1.5,1]),
  mini([('Firmware setup / boot menu','Usually F11 / F12 or Esc / F2 / Del (varies by vendor).'),('BMC / remote console','Reach the boot menu remotely via BMC (e.g. IPMI, iDRAC, iLO).'),('UEFI shell','Built-in shell for inspection and manual booting.'),('Network boot','PXE or HTTP boot via UEFI network drivers.')]))
kp = col('<b style="font-size:24px;color:#2b8a3e">Key points</b>', ul(['Boot entries live in UEFI **NVRAM** variables (e.g. Boot0003, Boot0004).','**BootOrder** defines the boot sequence.','`efibootmgr` reads and manages entries.','`grub-install` normally registers the loader and creates the NVRAM entry.','A copied disk may not boot on another machine until its entries are recreated.','Fallback path `EFI/BOOT/BOOTX64.EFI` can help (standard removable-media path).']))
p4 = panel('4. UEFI NVRAM boot entries and firmware features', row(nv,kp,flex=[1.6,1]),'c6')
# Panel 2 legacy
bios_flow = '<div class="cards">' + ''.join(f'<div class="card" style="background:#eaf1fb"><div class="ic">{i}</div><b>{t}</b>{md(d)}</div>' for i,t,d in [('&#128190;','BIOS (legacy)',''),('&#128221;','Read MBR','first 512 B'),('&#128196;','MBR boot code','tiny, stage 1'),('&#128190;','Load core.img','from the post-MBR gap, up to 1 MiB'),('&#128025;','GRUB','full loader: understands filesystems, loads kernel and initramfs')]) + '</div>'
p2 = panel('2. Legacy BIOS + MBR boot path', col(
  '<div style="font-size:22px"><b>How it works:</b> BIOS reads the first sector (MBR), which loads the next stage (GRUB `core.img`) from the post-MBR gap, and GRUB then loads the kernel and initramfs.</div>',
  bios_flow,
  row(col(small('MBR layout (512 bytes)'), bar([('446 B boot code',9,'#cfe3ff'),('64 B partition table',6,'#fde2b5'),('2 B 0x55AA',2.2,'#f7c6c6')]), '<div style="font-size:20px">441 bytes executable code + 4-byte disk signature. Partition table is 4 x 16-byte entries. Total: 512 bytes.</div>'),
      col(small('Key takeaways (BIOS + MBR)'), ul(['The MBR is only 512 bytes.','Its code is too small to boot a kernel, so GRUB uses multiple stages.','The post-MBR gap (traditionally 1 MiB offset) stores `core.img` (stage 2).']))),
  small('BIOS + GPT: the BIOS boot partition'),
  row(tree('''Disk (GPT)
 GPT header (LBA 1)
 GPT entry array
 BIOS Boot Partition
   GUID 21686148-6449-
   6E6F-744E-656564454649
 Linux partitions (/, /boot, etc.)'''),
      ul(['On a BIOS system with a GPT disk, the post-MBR gap is used by GPT metadata.','GRUB therefore needs a dedicated BIOS boot partition to store its core.','It is a small partition (e.g. 1-4 MiB), not mounted, used only by GRUB.']),flex=[1,1.2])),'c1')
# Panel 3 UEFI
p3 = panel('3. UEFI boot path', col(
  '<div style="font-size:22px"><b>How it works:</b> UEFI reads the GPT, finds the EFI System Partition (ESP), and loads a vendor EFI executable (e.g. GRUB) from a standard filesystem (FAT32/VFAT).</div>',
  fc('UEFI firmware','reads GPT, not raw sectors'), dn(), fc('GPT partition table','discovers partitions, including the ESP'), dn(),
  fc('EFI System Partition (ESP)','Type EF00<br>GUID C12A7328-F81F-11D2-BA4B-00A0C93EC93B<br>Filesystem FAT32 / VFAT<br>Mounted (Linux): /boot/efi', y=True), dn(),
  fc('Load EFI boot loader','e.g. \\EFI\\ubuntu\\grubx64.efi'), dn(), fc('Boot kernel + initramfs','via the boot loader, e.g. GRUB'),
  small('Important details'),
  row(tree('''/boot/efi/EFI/
 ubuntu/
   shimx64.efi
   grubx64.efi
 redhat/
   grubx64.efi
 BOOT/BOOTX64.EFI  (fallback)'''),
      ul(['UEFI loads ordinary EFI files, not raw boot sectors.','The ESP is a FAT32/VFAT filesystem, normally mounted at `/boot/efi`.','A BIOS GRUB binary cannot simply be copied as an UEFI loader: install the UEFI build of GRUB.']),flex=[1,1.3])),'c2')
# Panel 5
p5 = panel('5. Do not confuse these partitions', table(['Aspect','EFI System Partition (ESP)','BIOS boot partition'],[
 ['Purpose','Holds EFI executables (e.g. GRUB, shim)','Holds GRUB core (`core.img`) for BIOS + GPT'],
 ['Used with','UEFI','BIOS (when using GPT)'],
 ['Partition type','`EF00`','GUID 21686148-6449-6E6F-744E-656564454649'],
 ['Filesystem','FAT32 / VFAT','None (raw space, not a filesystem)'],
 ['Typical size','100-512 MiB (commonly 260 MiB)','1-4 MiB'],
 ['Mount point (Linux)','`/boot/efi`','Not mounted'],
]) + note('These serve different boot modes and should not be confused.'),'c4')
# Panel 6
p6 = panel('6. Field diagnostics: inspect before changing boot order', table(['Command','What it does'],[
 ['`[ -d /sys/firmware/efi ] && echo UEFI || echo BIOS`','Identify current firmware mode (UEFI or legacy BIOS)'],
 ['`efibootmgr -v`','Show UEFI boot entries, order and paths'],
 ['`sudo efibootmgr -n 0003`','One-time next boot to entry 0003 (no permanent change)'],
 ['`lsblk -f | grep -i vfat`','List VFAT/FAT32 filesystems (to find the ESP)'],
 ['`findmnt /boot/efi`','Check the ESP is mounted and where'],
 ['`ls /boot/efi/EFI`','List vendor directories and .efi files'],
 ['`sudo mokutil --sb-state`','Check Secure Boot state (enabled/disabled)'],
 ['`bootctl status`','Show systemd-boot view (relevant only if systemd-boot is used)'],
]) + red('Important','Inspect the current settings and boot entries before changing the boot order.'),'c5')
symp = panel('Symptom to check: diagnostic starting points (not guaranteed root causes)', '<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:12px">' +
  sym(1,('No firmware / POST output','black screen, no vendor logo'),'Check hardware / firmware: power, memory, firmware settings.') +
  sym(2,('Firmware runs, but no boot entry or device found',''),'Check boot order, ESP (existence and files), NVRAM entries (`efibootmgr`), disk.') +
  sym(3,('UEFI entry exists, but loader fails to start','e.g. "not found", boot loop'),'Check EFI file path, file presence, and that you are using the correct UEFI build (`grubx64.efi`).') +
  sym(4,('BIOS + GPT system, GRUB fails to load','e.g. grub rescue prompt'),'Verify the BIOS boot partition (GUID 21686148-...) exists and is correctly configured.') + '</div>','warn')
blocks=[
 g3('0.95fr 1.05fr',cells=[p1,p4]),
 g3('1.12fr 1fr 0.95fr',cells=[p2,p3,col(p5,p6)]),
 symp,
 final('BIOS finds boot code in sectors. UEFI finds an EFI application on the ESP. Identify the firmware mode before repairing the boot path.')]
print(land_page('Boot and Processes: 1.14 Firmware Deep Dive: BIOS vs UEFI','Understand what firmware does, how BIOS and UEFI boot mechanisms work (MBR/GPT/ESP), how NVRAM boot entries work, and how to inspect and troubleshoot.',blocks,OUT+'linux-boot-firmware-deep-dive.png'))
