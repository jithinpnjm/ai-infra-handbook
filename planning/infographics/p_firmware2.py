src=open('p_firmware.py').read().split("blocks=[")[0]
exec(src)
import ig2
G='Understand '
def mk(name,title,goal,blocks,H):
    print(land_page(title,goal,blocks,OUT+name,W2=2200,H2=H))
mk('linux-boot-2a-firmware-and-bios.png','Firmware: What It Does and the Legacy BIOS Path (2a)',
 'what firmware does before Linux exists and how a legacy BIOS system finds and starts GRUB (MBR, core.img, BIOS boot partition).',
 [g3('1fr',cells=[p1]), g3('1fr',cells=[p2]), final('The firmware runs first and only hands control to a boot loader. On BIOS, the boot loader is found in sectors: a tiny MBR stage loads `core.img`, which loads GRUB.')],1500)
mk('linux-boot-2b-uefi-nvram-partitions.png','Firmware: The UEFI Path, NVRAM Entries and Partitions (2b)',
 'how UEFI finds a boot loader through the ESP and NVRAM entries, and why the ESP and the BIOS boot partition are different things.',
 [g3('1fr 1fr',cells=[p3,col(p5)]), g3('1fr',cells=[p4]), final('UEFI finds an EFI application on the ESP using NVRAM boot entries. Never confuse the ESP (UEFI) with the BIOS boot partition (BIOS + GPT).')],1850)
mk('linux-boot-2c-firmware-diagnostics.png','Firmware: Field Diagnostics and Where to Look (2c)',
 'which commands show the firmware mode, boot entries and ESP state, and how a symptom points to the next check.',
 [g3('1fr',cells=[p6]), g3('1fr',cells=[symp]), final('Identify the firmware mode and inspect entries before repairing the boot path or changing the boot order.')],1500)
